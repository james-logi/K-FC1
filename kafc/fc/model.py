"""센터 전체 6개 영역 통합 이산사건 모델 (빠른 모드).

상세 운영 시나리오(기본, 2026-12-11~: 포장 셀 type "pick_bag" → flow="bag")
  ④ 포장: 주문을 bag 크기가 맞는 포장 셀(WIP 상한)에 배정 → 보관 로봇이 블루 토트를 셀로 → 피스피킹 로봇이
          오토배거(폴리백)에 직접 투입 → 주문 완료 시 실링·송장(사이클 R8) → 폴리백이 출고 컨베이어(box_conveyor_s)로
  ⑤·⑥ 아래 흐름과 같음(팔레타이징 단위 = 폴리백)

이전 상세 시나리오(flow="tote", pick_robot/pick_worker)
  ① 입고: 트럭(팔레트 n개) → 팔레트 AMR 하역 → 디팔레타이저 투입 위치
  ② 소분: 디팔레타이징 로봇(라인별) → 케이스 컨베이어 → 소분 셀(디캡 + 피스피킹) → AGV 위 블루 토트
          → 토트가 차면 보관 로봇이 랙에 적치(③), 빈 케이스는 배출 라인
  ④ 포장: 주문의 각 상품 라인을 대기가 가장 짧은 피킹 셀에 배정 → 보관 로봇이 블루 토트를 셀로 →
          피스피킹 로봇(PoC 파지 모델)이 레드 토트에 투입 → 모든 라인이 담기면 레드 토트가 포장대로
          → 작업자 검수·박스 포장 → 출고 컨베이어
  ⑤ 출고 처리: 권역별 로봇 팔레타이저 → 팔레트 마감 → 랩핑
  ⑥ 출고: 팔레트 AMR 상차 → 출차

경진대회 기준 흐름(flow="bag", legacy 유형)
  출고: 주문 접수[데이터] → ③ 보관(로봇이 빈 운반) → ④ 포장(스테이션·로봇팔/작업자) → bag
        → ⑤ 출고 처리(분류 → 권역·출차별 롤케이지 → 케이지 이송) → ⑥ 출고(도크 상차 → 출차)
  입고: 트럭 도착 → ① 하역(팔레트) → ② 소분(케이스 → 빈) → ③ 보관(로봇 적치, 출고 로봇과 공유)
  자동화 불가 주문[데이터] → 수작업 라인(가정) → ⑤ → ⑥

보관·포장의 시간은 정밀 엔진(kafc.sim) 결과와 PoC에서 보정한다:
  로봇 반출·반입 이동시간 = 정밀 엔진 tasks.parquet 경험분포(무작위 표본)
  로봇팔 = PoC 포장형태별 성공확률·비전·파지 시간 + 규칙 R7 (스캔·복귀·이송·투입), bag 사이클 R8
정밀 엔진과 달리 빈 선택·고장·잼·소모품은 모델링하지 않는다(정밀 모드는 F2·F3).
"""
from __future__ import annotations

import heapq
import math
import random
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import OUT_DIR, PACKAGING_TYPES, ROOT, WAVES
from ..sim import config as SC
from .catalog import CAGE_MOVERS, TYPES, ZONES, CenterCfg

T0 = pd.Timestamp("2026-11-09")
BAG_EQ = {"S": 1.0, "M": 1.5, "L": 2.5}
CALIB_RUN = ROOT / "out" / "runs" / "FINAL_S2"
CACHE = ROOT / "out" / "fc"


def ts(text: str) -> float:
    """'11/11 14:00' → 시뮬레이션 초."""
    return (pd.Timestamp(f"2026/{text}") - T0).total_seconds()


def clock(t: float) -> str:
    return (T0 + pd.Timedelta(seconds=float(t))).strftime("%m/%d %H:%M")


def is_day(t: float) -> bool:
    h = (t % 86400) / 3600
    return 8 <= h < 20


def in_hours(t: float, hours: tuple) -> bool:
    h0, h1 = hours
    h = (t % 86400) / 3600
    return h0 <= h < h1 if h0 <= h1 else (h >= h0 or h < h1)


# 시간당 물동량 집계: 자원(Pool) 이름 → 공정 키
THR_KEYS = {"inbound": ("① 하역", "팔레트"), "depal": ("② 디팔레타이징", "케이스"), "decant": ("② 소분", "케이스"),
            "storage": ("③ 보관 로봇 반송", "토트"), "picking": ("④ 피킹", "상품"), "pack_desk": ("④' 포장대", "주문"),
            "na_line": ("④'' 예외 처리(수작업)", "주문"), "sortation": ("⑤ 소터·슈트", "폴리백"), "palletize": ("⑤ 팔레타이징", "토트·박스"), "cage_mover": ("⑤ 랩핑", "팔레트"),
            "shipping": ("⑥ 상차", "팔레트")}


def THR_OF(name: str):
    for pre, k in (("하역", "inbound"), ("디팔레타이저", "depal"), ("소분", "decant"), ("포장대", "pack_desk"),
                   ("수작업", "na_line"), ("팔레타이저", "palletize"), ("분류", "sortation"), ("케이지", "cage_mover"), ("상차", "shipping")):
        if name.startswith(pre):
            return k
    return None


# =========================================================================== 입력
@lru_cache(maxsize=1)
def load_inputs() -> dict:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / "inputs.npz"
    if p.exists():
        z = np.load(p, allow_pickle=True)
        return {k: z[k] for k in z.files}
    o = pd.read_csv(OUT_DIR / "orders_judged.csv", encoding="utf-8-sig", keep_default_na=False,
                    usecols=["order_id", "t_s", "units", "bag", "automatable", "deadline_s", "order_date"])
    o["automatable"] = o["automatable"].astype(str).eq("True")
    li = pd.read_csv(OUT_DIR / "order_lines_clean.csv", encoding="utf-8-sig", usecols=["order_id", "sku_id", "qty"])
    sku = pd.read_csv(OUT_DIR / "sku_clean.csv", encoding="utf-8-sig", usecols=["sku_id", "packaging_type"])
    pk = {k: i for i, k in enumerate(PACKAGING_TYPES)}
    li = li.merge(sku, on="sku_id", how="left")
    li["pkg"] = li["packaging_type"].map(pk).fillna(0).astype(np.int8)
    o = o.sort_values("t_s", kind="stable").reset_index(drop=True)
    oi = pd.Series(np.arange(len(o)), index=o["order_id"])
    li = li[li["order_id"].isin(oi.index) & (li["qty"] > 0)].copy()
    li["oi"] = oi.loc[li["order_id"]].to_numpy()
    li = li.sort_values("oi", kind="stable")
    starts = np.searchsorted(li["oi"].to_numpy(), np.arange(len(o) + 1))
    t = pd.read_parquet(CALIB_RUN / "tasks.parquet", columns=["t_assign", "t_at_station", "t_undock", "t_end"])
    fetch = (t["t_at_station"] - t["t_assign"]).to_numpy()
    ret = (t["t_end"] - t["t_undock"]).dropna().to_numpy()
    d = {
        "o_t": o["t_s"].to_numpy(float), "o_units": o["units"].to_numpy(np.int32),
        "o_bag": o["bag"].map({"S": 0, "M": 1, "L": 2}).fillna(2).to_numpy(np.int8),
        "o_auto": o["automatable"].to_numpy(bool), "o_due": o["deadline_s"].replace("", np.nan).astype(float).to_numpy(),
        "o_date": o["order_date"].to_numpy(str), "l_start": starts.astype(np.int64),
        "l_qty": li["qty"].to_numpy(np.int32), "l_pkg": li["pkg"].to_numpy(np.int8),
        "fetch": np.sort(fetch), "ret": np.sort(ret),
    }
    np.savez_compressed(p, **d)
    return d


# =========================================================================== 자원
class Pool:
    """다중 서버 FIFO 대기열. 근무조별 가용 서버 수, 대기·가동 통계."""

    def __init__(self, sim: "CenterSim", name: str, zone: str, units: int, staff_per: float,
                 staff_day: float, staff_night: float, peak: int = 0, peak_hours: tuple = (0, 0)):
        self.sim, self.name, self.zone = sim, name, zone
        self.peak, self.peak_hours = peak, peak_hours      # 피크 시간대에만 추가로 가동하는 설비 수
        self.units, self.staff_per = units, staff_per
        self.staff_day, self.staff_night = staff_day, staff_night
        self.q: deque = deque()
        self.busy = 0
        self.servers = self.capacity(sim.now)
        self.last = sim.now
        self.busy_int = self.srv_int = self.q_int = 0.0
        self.free = list(range(units))          # 설비 슬롯(3D 표시용 번호)
        self.done_slot = -1                     # 완료 콜백 중인 작업의 슬롯

    def capacity(self, t: float) -> int:
        extra = self.peak if self.peak and in_hours(t, self.peak_hours) else 0
        if self.staff_per <= 0:
            return self.units - self.peak + extra
        staff = self.staff_day if is_day(t) else self.staff_night
        return int(min(self.units, math.floor(staff / self.staff_per + 1e-9)))

    def _acc(self):
        dt = self.sim.now - self.last
        if dt > 0:
            self.busy_int += self.busy * dt
            self.srv_int += max(self.servers, self.busy) * dt
            self.q_int += len(self.q) * dt
            self.last = self.sim.now

    def reshift(self):
        self._acc()
        self.servers = self.capacity(self.sim.now)
        self._kick()

    def submit(self, dur: float, done, arg):
        self._acc()
        self.q.append((self.sim.now, dur, done, arg))
        self._kick()

    def _kick(self):
        while self.q and self.busy < self.servers:
            t_in, dur, done, arg = self.q.popleft()
            self.busy += 1
            slot = heapq.heappop(self.free) if self.free else -1
            self.sim.wait_log(self.zone, t_in, self.sim.now)
            if self.sim.tw:
                self.sim.rec("pool", self.sim.now, self.sim.now + dur, [self.name, slot, _tag(arg), round(t_in, 1)])
            self.sim.push(self.sim.now + dur, self._finish, (done, arg, slot))

    def _finish(self, pair):
        self._acc()
        self.sim.count(THR_OF(self.name))
        self.busy -= 1
        done, arg, slot = pair
        if slot >= 0:
            heapq.heappush(self.free, slot)
        self.done_slot = slot
        done(arg)
        self._kick()

    def stats(self) -> tuple[float, float, int]:
        self._acc()
        return self.busy_int, self.srv_int, len(self.q)


_LOC0 = [0, 25.2, 40.0, 3.35, 0]


def _tag(arg):
    if isinstance(arg, (int, np.integer)):
        return int(arg)
    if isinstance(arg, tuple):
        return int(arg[0])
    if isinstance(arg, list):
        return int(arg[3])
    return -1


@dataclass
class Station:
    i: int
    bag: int
    active: bool = True
    wip: int = 0
    docked: deque = field(default_factory=deque)     # 도킹된 작업(task id)
    waiting: deque = field(default_factory=deque)    # 포트 대기 로봇 작업
    docking: int = 0
    arm_busy: bool = False
    bagger_free_at: float = 0.0
    first_item: bool = True
    busy_t: float = 0.0
    units: int = 0
    ports: list = field(default_factory=lambda: [None, None])


# =========================================================================== 모델
class CenterSim:
    def __init__(self, cfg: CenterCfg, trace: tuple | None = None):
        self.cfg = cfg
        self.tw = trace                 # (시작, 끝) 시뮬레이션 초 — 3D 재생용 개체 궤적 기록 구간
        self.tr: dict = {k: [] for k in ("pool", "r", "pick", "bag", "chute", "otote", "tplace", "cage", "ship", "pallet", "truck",
                                         "case", "red", "box")}
        self.tr_init: list = []
        self.d = load_inputs()
        self.rng = random.Random(cfg.seed)
        self.now = ts(cfg.start)
        self.t_end = ts(cfg.end)
        self.heap: list = []
        self.seq = 0
        self.hour_wait: dict = {}       # (zone, hour) → [wait 합, 건수]
        self.thr: dict = {}             # (공정, 분) → 처리 완료 건수(시간당 물동량 집계용)
        self.snap: list = []
        # ---- 구성
        z = {k: cfg.zone(k) for k in ZONES}
        self.z = z
        tin, tdc = TYPES["inbound"][z["inbound"].type], TYPES["decant"][z["decant"].type]
        self.t_sto, self.t_pack = TYPES["storage"][z["storage"].type], TYPES["packing"][z["packing"].type]
        tso, tsh = TYPES["sortation"][z["sortation"].type], TYPES["shipping"][z["shipping"].type]
        self.unload = Pool(self, "하역", "inbound", z["inbound"].units, tin["staff"], z["inbound"].staff_day, z["inbound"].staff_night)
        self.decant = Pool(self, "소분", "decant", z["decant"].units, tdc["staff"], z["decant"].staff_day, z["decant"].staff_night)
        self.flow = "bag" if self.t_pack.get("bag") else "tote"
        self.totepal = "tote_s" in tso
        self.chutes = []
        if self.totepal:         # 소터 → 셀별 분기 슈트(권역 토트) → 만재 토트를 팔레트에 적층하는 로봇 1대
            n_pal = max(1, z["sortation"].units)
            self.pals = [Pool(self, f"팔레타이저{k + 1}", "sortation", 1, 0, 0, 0) for k in range(n_pal)]
            self.chutes = [Pool(self, f"분류 슈트{k + 1}", "sortation", 1, 0, 0, 0) for k in range(n_pal)]
            self.sorter = self.pals[0]
        elif "box_s" in tso:     # 팔레타이징 셀: 셀마다 담당 권역이 고정된 단일 서버
            n_pal = max(1, z["sortation"].units)
            per = tso["staff"]
            pk = [1 if k < cfg.pal_peak else 0 for k in range(n_pal)]       # 피크 모듈: 셀 k의 2번째 로봇(슬롯 1)
            self.pals = [Pool(self, f"팔레타이저{k + 1}", "sortation", (1 if k < z["sortation"].units else 0) + pk[k], per,
                              z["sortation"].staff_day / n_pal, z["sortation"].staff_night / n_pal,
                              pk[k], tuple(cfg.pal_peak_hours)) for k in range(n_pal)]
            self.sorter = self.pals[0]
        else:
            self.pals = []
            self.sorter = Pool(self, "분류", "sortation", z["sortation"].units, tso["staff"], z["sortation"].staff_day, z["sortation"].staff_night)
        mv = CAGE_MOVERS[cfg.cage_mover]
        self.mover = Pool(self, "케이지 이송", "sortation", cfg.cage_movers, mv["staff"], cfg.cage_movers, cfg.cage_movers_staff_night)
        self.loader = Pool(self, "상차", "shipping", z["shipping"].units, tsh["staff"], z["shipping"].staff_day, z["shipping"].staff_night)
        self.na = Pool(self, "수작업 라인", "na_line", cfg.na_stations if cfg.na_line else 0, 1, cfg.na_staff_day, cfg.na_staff_night)
        self.pack = Pool(self, "포장대", "pack_desk", cfg.pack_desks if self.flow == "tote" else 0, 1,
                         cfg.pack_staff_day, cfg.pack_staff_night)
        # 디팔레타이저(라인별) + 소분 셀(라인별로 나눠 배치: 셀 g는 라인 g % L)
        self.t_dec = tdc
        self.new_in = "decap_s" in tdc
        L = max(1, cfg.depal_lines)
        self.L = L
        self.depal = [Pool(self, f"디팔레타이저{l + 1}", "decant", 1, 0, 0, 0) for l in range(L)] if self.new_in else []
        nd = z["decant"].units
        self.decs = [Pool(self, f"소분 셀 라인{l + 1}", "decant", len(range(l, nd, L)), tdc["staff"],
                          z["decant"].staff_day * len(range(l, nd, L)) / max(nd, 1),
                          z["decant"].staff_night * len(range(l, nd, L)) / max(nd, 1)) for l in range(L)] if self.new_in else []
        self.cell_fill = [0] * max(nd, 1)       # 채우는 중인 토트의 상품 수
        self.cell_full = [0] * max(nd, 1)       # 다 찼으나 AGV가 아직 없는 토트 수
        self.cell_rb = [None] * max(nd, 1)      # (로봇, 요청 시각, 도착 시각 or None)
        self.pools = [self.unload, self.decant, self.mover, self.loader, self.na, self.pack] + self.depal + self.decs + \
            (self.pals if self.pals else [self.sorter]) + self.chutes
        self.r_unload, self.r_load = 3600 / tin["rate"], 3600 / tsh["rate"]
        self.r_decant = 3600 / tdc["rate"] if "rate" in tdc else tdc["decap_s"] + tdc["unit_s"] * cfg.units_per_case
        self.t_so = tso
        self.r_sort = 3600 / tso["rate"] if "rate" in tso else tso.get("box_s", tso.get("tote_s"))
        self.totes: dict = {}          # (권역, 출차) → [S 환산 폴리백, 주문들, 토트 id]
        self.tpal: dict = {}           # (권역, 출차) → [적층 토트 수, 주문들, 팔레트 id, 적층 대기 토트 수, 마감 여부]
        self.n_tote = 0
        self.move_s = mv["move_s"]
        # 보관(로봇)
        self.n_rb = z["storage"].units
        self.idle_rb = list(range(self.n_rb))
        self.rb_work = [0.0] * self.n_rb
        self.rb_state = ["idle"] * self.n_rb
        self.pick_q: deque = deque()
        self.put_q: deque = deque()
        self.ch_slots = list(range(cfg.chargers)) if self.t_sto.get("battery") else []
        self.ch_q: deque = deque()
        self.rb_pos = [[1, (r * 7) % max(1, cfg.zone("packing").units), 0, 0] for r in range(self.n_rb)]
        self.loc_rng = random.Random(cfg.seed + 7)
        self.n_pallet = self.n_cage = self.n_truck = 0
        # 레드 토트(주문별 합포장)
        self.red_free = list(range(cfg.red_totes))
        self.o_red: dict = {}
        self.st_pend = [0] * z["packing"].units
        # 포장
        bags = (cfg.station_bags * 10)[: z["packing"].units]
        self.st = [Station(i, "SML".index(b)) for i, b in enumerate(bags)]
        self.pack_staff_per = self.t_pack["staff"]
        self.pool_o = [deque(), deque(), deque()]
        arm = SC.ArmParams.from_poc()
        if cfg.gripper:
            arm = arm.with_gripper()
        self.p_ok = [max(0.0, 1 - (1 - arm.p[p]) * cfg.p_fail_mult) for p in PACKAGING_TYPES]
        self.att = [arm.vision[p] + arm.grasp[p] for p in PACKAGING_TYPES]
        # 작업·주문 상태
        self.tasks: list = []          # [order, station, units_left, pkg, robot, loc, port, t_dock]
        self.o_left: dict = {}
        self.o_station: dict = {}
        self.o_exc: set = set()
        self.bag_done: dict = {}       # order → bag 완료 시각
        self.ship: dict = {}           # order → 출차 시각
        # 출고 처리
        self.departures = self._departures()
        self.cages: dict = {}          # (route, dep) → [eq, orders]
        self.staged: dict = {}         # dep → [cage...]
        self.loaded: dict = {}         # dep → 상차 완료 케이지 수
        self.cage_log: list = []
        # 입고
        self.in_pallets = self.in_cases = self.bins_put = 0
        self.case_units = 0
        self.put_lat: list = []
        self.counts = {k: 0 for k in ["orders", "bags", "sorted", "cages", "shipped_cages", "pallets", "cases",
                                       "putaways", "exceptions"]}

    # ------------------------------------------------------------------ 이벤트 기본
    def push(self, t, fn, arg=None):
        self.seq += 1
        heapq.heappush(self.heap, (t, self.seq, fn, arg))

    def rec(self, kind, t0, t1, data):
        if t1 >= self.tw[0] and t0 <= self.tw[1]:
            self.tr[kind].append([round(t0, 2), round(t1, 2), *data])

    def rand_loc(self):
        """랙 로케이션 무작위 표본 [0, x, 깊이, 높이, 면] — 정밀 엔진의 빈 선택 대신(표시용)."""
        if not self.tw or not (self.tw[0] - 7200 <= self.now <= self.tw[1]):
            return _LOC0          # 재생 구간 밖에서는 위치를 쓰지 않음(속도)
        g = self.loc_rng
        a, col, lv = g.randrange(20), g.randrange(125), g.randrange(22)
        return [0, round(1.2 + a * 2.4, 2), round(6.0 + col * 0.7, 2), round(0.35 + lv * 0.5, 2), g.randrange(2)]

    def on_trace_start(self, _):
        self.tr_init = [list(p) for p in self.rb_pos]

    def count(self, key):
        if key:
            k = (key, int(self.now // 60))
            self.thr[k] = self.thr.get(k, 0) + 1

    def wait_log(self, zone, t_in, t_out):
        k = (zone, int(t_out // 3600))
        a = self.hour_wait.setdefault(k, [0.0, 0])
        a[0] += t_out - t_in
        a[1] += 1

    def run(self, progress=None):
        d = self.d
        t0, t1 = self.now, self.t_end
        idx = np.where((d["o_t"] >= t0) & (d["o_t"] < t1))[0]
        for i in idx:
            self.push(float(d["o_t"][i]), self.on_order, int(i))
        h = math.floor(t0 / 3600) * 3600
        while h < t1:
            h += 3600
            hh = (h % 86400) / 3600
            if hh in (8, 20) or (self.cfg.pal_peak and hh in [x % 24 for x in self.cfg.pal_peak_hours]):
                self.push(h, self.on_shift)
        for t in np.arange(math.ceil(t0 / 60) * 60, t1, 60):
            self.push(float(t), self.on_snap)
        self._schedule_inbound(t0, t1)
        if self.tw:
            self.push(self.tw[0], self.on_trace_start)
        for dep in self.departures:
            if t0 < dep <= t1 + 86400:
                self.push(dep - 45 * 60, self.on_cutoff, dep)
                self.push(dep - self.cfg.dock_open_min * 60, self.on_dock_open, dep)
                self.push(dep, self.on_depart, dep)
        self.dock_open: set = set()
        self.on_shift(None)
        n = 0
        while self.heap:
            t, _, fn, arg = heapq.heappop(self.heap)
            if t > t1 + 86400:
                break
            self.now = t
            fn(arg)
            n += 1
            if progress and n % 200000 == 0:
                progress(t)
        self.now = min(self.now, t1 + 86400)
        # 끝까지 시작하지 못한 작업의 대기도 기록(서버 0대·무인 시간대 병목이 드러나도록)
        for p in self.pools:
            for item in p.q:
                self._wait_span(p.zone, item[0])
        for q, zone in [(self.pick_q, "storage"), (self.put_q, "storage")] + [(q, "packing") for q in self.pool_o]:
            for item in q:
                self._wait_span(zone, item[0])
        for dep, cages in self.staged.items():
            for c in cages:
                self._wait_span("shipping", max(c[2], dep - self.cfg.dock_open_min * 60))
        return self

    def _wait_span(self, zone, t_in):
        """미시작 작업: t_in부터 종료 시각까지 시간대별로 대기를 나눠 기록."""
        t = t_in
        while t < self.now:
            h_end = (math.floor(t / 3600) + 1) * 3600
            k = (zone, int(t // 3600))
            a = self.hour_wait.setdefault(k, [0.0, 0])
            a[0] += min(h_end, self.now) - t_in
            a[1] += 1
            t = h_end

    def on_shift(self, _):
        for p in self.pools:
            p.reshift()
        per = self.pack_staff_per
        zc = self.z["packing"]
        n_act = len(self.st) if per <= 0 else int(min(len(self.st), (zc.staff_day if is_day(self.now) else zc.staff_night) / per))
        for s in self.st:
            s.active = s.i < n_act
        for b in range(3):
            self.release(b)
        self.release_tote()
        for s in self.st:
            self.arm_try(s)

    # ------------------------------------------------------------------ 주문 → 보관·포장
    def on_order(self, i):
        self.counts["orders"] += 1
        if not self.d["o_auto"][i]:
            if self.cfg.na_line:
                dur = self.cfg.na_order_s + self.cfg.na_unit_s * int(self.d["o_units"][i])
                self.na.submit(dur * (0.7 + 0.6 * self.rng.random()), self.on_na_done, i)
            return
        b = int(self.d["o_bag"][i])
        if self.flow == "tote":
            self.pool_o[0].append((self.now, i))
            self.release_tote()
            return
        self.pool_o[b].append((self.now, i))
        self.release(b)

    def on_na_done(self, i):
        self.bag_done[i] = self.now
        if self.tw:
            self.rec("bag", self.now, self.now, [int(i), -1, 2, self.na.done_slot])
        if self.flow == "tote" or not self.t_pack.get("legacy"):
            self.push(self.now + self.cfg.box_conveyor_s, self._to_sort_ev, (i, 2))
        else:
            self.to_sort(i, 2)

    def release_tote(self):
        """레드 토트가 있으면 주문을 투입하고, 각 상품 라인을 대기 작업이 가장 적은 피킹 셀에 배정."""
        q = self.pool_o[0]
        if self.flow != "tote" or not q or not self.red_free:
            return
        act = [s for s in self.st if s.active]
        while q and self.red_free and act:
            t_in, i = q.popleft()
            self.wait_log("packing", t_in, self.now)
            red = heapq.heappop(self.red_free)
            self.o_red[i] = red
            l0, l1 = int(self.d["l_start"][i]), int(self.d["l_start"][i + 1])
            lines = [(int(self.d["l_qty"][l]), int(self.d["l_pkg"][l])) for l in range(l0, l1)] or \
                [(int(self.d["o_units"][i]), 0)]
            n_units = 0
            for q_, pkg in lines:
                s = min(act, key=lambda x: self.st_pend[x.i])
                self.st_pend[s.i] += 1
                n_units += q_
                self.tasks.append([i, s.i, q_, pkg, -1, None, -1, 0.0])
                self.pick_q.append((self.now, len(self.tasks) - 1))
            self.o_left[i] = n_units
            if self.tw:
                self.rec("red", self.now, self.now, [int(i), red, "open"])
        self.dispatch()

    def release(self, b):
        if self.flow == "tote":
            return
        q = self.pool_o[b]
        while q:
            cand = [s for s in self.st if s.bag == b and s.active and s.wip < self.cfg.wip]
            if not cand:
                return
            s = min(cand, key=lambda x: x.wip)
            t_in, i = q.popleft()
            self.wait_log("packing", t_in, self.now)
            s.wip += 1
            self.o_station[i] = s.i
            l0, l1 = int(self.d["l_start"][i]), int(self.d["l_start"][i + 1])
            n_units = 0
            for l in range(l0, l1):
                q_ = int(self.d["l_qty"][l])
                n_units += q_
                self.tasks.append([i, s.i, q_, int(self.d["l_pkg"][l]), -1, None, -1, 0.0])
                self.pick_q.append((self.now, len(self.tasks) - 1))
            if n_units == 0:     # 라인 정보 없는 주문(방어)
                self.tasks.append([i, s.i, int(self.d["o_units"][i]), 0, -1, None, -1, 0.0])
                self.pick_q.append((self.now, len(self.tasks) - 1))
                n_units = int(self.d["o_units"][i])
            self.o_left[i] = n_units
        self.dispatch()

    def _sample(self, arr, mult):
        return float(arr[int(self.rng.random() * len(arr))]) * mult

    def dispatch(self):
        while self.idle_rb and (self.pick_q or self.put_q):
            use_put = self.put_q and (not self.pick_q or self.cfg.putaway_priority == "high")
            r = self.idle_rb.pop()
            if use_put:
                t_in, cell = self.put_q.popleft()
                self.wait_log("storage", t_in, self.now)
                if cell >= 0:
                    self._send_to_cell(r, cell, t_in)
                    continue
                dur = self._sample(self.d["fetch"], self.t_sto["fetch_mult"]) + self._sample(self.d["ret"], self.t_sto["return_mult"])
                self.rb_state[r] = "put"
                self.rb_work[r] += dur
                self.put_lat.append(self.now - t_in)
                loc = self.rand_loc()
                if self.tw:
                    self.rec("r", self.now, self.now + dur, [r, "put", self.rb_pos[r], loc, cell])
                self.rb_pos[r] = loc
                self.push(self.now + dur, self.on_put_done, r)
            else:
                t_in, tid = self.pick_q.popleft()
                self.wait_log("storage", t_in, self.now)
                task = self.tasks[tid]
                task[4] = r
                task[5] = self.rand_loc()
                self.rb_state[r] = "fetch"
                dur = self._sample(self.d["fetch"], self.t_sto["fetch_mult"])
                self.rb_work[r] += dur
                if self.tw:
                    self.rec("r", self.now, self.now + dur, [r, "fetch", self.rb_pos[r], task[5], task[1]])
                self.rb_pos[r] = [1, task[1], 0, 0]
                self.push(self.now + dur, self.on_at_station, tid)

    # ---- 소분 셀: 보관 로봇(AGV)이 셀 포트에서 블루 토트를 받친 채 대기 → 토트가 차면 랙으로
    def _cell_need(self, cell):
        if self.cell_rb[cell] is None and (self.cell_full[cell] > 0 or self.cell_fill[cell] > 0):
            self.cell_rb[cell] = (-1, self.now, None)
            self.put_q.append((self.now, cell))
            self.dispatch()

    def _send_to_cell(self, r, cell, t_req):
        dur = self._sample(self.d["fetch"], self.t_sto["fetch_mult"])
        self.rb_state[r] = "put"
        self.rb_work[r] += dur
        self.cell_rb[cell] = (r, t_req, None)
        if self.tw:
            self.rec("r", self.now, self.now + dur, [r, "to_cell", self.rb_pos[r], cell])
        self.rb_pos[r] = [3, cell, 0, 0]
        self.push(self.now + dur, self.on_cell_arrive, (r, cell))

    def on_cell_arrive(self, rc):
        r, cell = rc
        _, t_req, _ = self.cell_rb[cell]
        self.cell_rb[cell] = (r, t_req, self.now)
        self.rb_state[r] = "cellwait"
        if self.cell_full[cell] > 0:
            self._cell_depart(cell)

    def _cell_depart(self, cell):
        r, t_req, t_arr = self.cell_rb[cell]
        self.cell_full[cell] -= 1
        self.cell_rb[cell] = None
        self.put_lat.append(self.now - t_req)
        loc = self.rand_loc()
        dur = self._sample(self.d["ret"], self.t_sto["return_mult"])
        self.rb_work[r] += dur
        self.rb_state[r] = "put"
        if self.tw:
            self.rec("r", t_arr, self.now, [r, "cellwait", cell])
            self.rec("r", self.now, self.now + dur, [r, "store", cell, loc])
        self.rb_pos[r] = loc
        self.push(self.now + dur, self.on_put_done, r)
        self._cell_need(cell)

    def on_put_done(self, r):
        self.count("storage")
        self.counts["putaways"] += 1
        self.robot_free(r)

    def robot_free(self, r):
        if self.t_sto.get("battery") and self.rb_work[r] >= SC.BATTERY_FULL_S - SC.BATTERY_LOW_S:
            self.rb_state[r] = "charge"
            if self.ch_slots:
                self._charge(r, heapq.heappop(self.ch_slots))
            else:
                self.ch_q.append((self.now, r))
            return
        self.rb_state[r] = "idle"
        self.idle_rb.append(r)
        self.dispatch()

    def _charge(self, r, c, t_wait=None):
        dur = self.rb_work[r] / SC.CHARGE_RATIO
        if self.tw:
            if t_wait is not None:
                self.rec("r", t_wait, self.now, [r, "chq", self.rb_pos[r], c])
            self.rec("r", self.now, self.now + dur, [r, "charge", self.rb_pos[r], c])
        self.rb_pos[r] = [2, c, 0, 0]
        self.push(self.now + dur, self.on_charged, (r, c))

    def on_charged(self, rc):
        r, c = rc
        self.rb_work[r] = 0.0
        self.rb_state[r] = "idle"
        self.idle_rb.append(r)
        if self.ch_q:
            t_w, r2 = self.ch_q.popleft()
            self._charge(r2, c, t_w)
        else:
            heapq.heappush(self.ch_slots, c)
        self.dispatch()

    def on_at_station(self, tid):
        s = self.st[self.tasks[tid][1]]
        self.rb_state[self.tasks[tid][4]] = "queue"
        s.waiting.append((self.now, tid))
        self.try_dock(s)

    def try_dock(self, s: Station):
        while s.waiting and None in s.ports:
            t_in, tid = s.waiting.popleft()
            port = s.ports.index(None)
            s.ports[port] = tid
            task = self.tasks[tid]
            task[6], task[7] = port, self.now
            s.docking += 1
            self.rb_state[task[4]] = "dock"
            if self.tw and self.now > t_in:
                self.rec("r", t_in, self.now, [task[4], "queue", s.i])
            self.push(self.now + SC.DOCK_S, self.on_docked, tid)

    def on_docked(self, tid):
        self.count("storage")
        s = self.st[self.tasks[tid][1]]
        s.docking -= 1
        s.docked.append(tid)
        self.arm_try(s)

    def arm_try(self, s: Station):
        if s.arm_busy or not s.docked or not s.active:
            return
        tid = s.docked[0]
        pkg = self.tasks[tid][3]
        ok = True
        if self.t_pack["model"] == "arm":
            dur = SC.SCAN_S if s.first_item else 0.0
            p, att = self.p_ok[pkg], self.att[pkg]
            ok, n = False, 0
            for n in range(1, SC.MAX_TRIES + 1):
                if self.rng.random() < p:
                    ok = True
                    break
            if ok:
                dur += (n - 1) * (att + SC.RETURN_S) + att + SC.TRANSFER_S + SC.PUT_S
            else:
                dur += n * att + (n - 1) * SC.RETURN_S
                self.o_exc.add(self.tasks[tid][0])
        else:
            dur = self.t_pack["unit_s"] * (0.7 + 0.6 * self.rng.random())
        dur *= self.cfg.calib_mult
        if self.tw:
            o = self.tasks[tid][0]
            self.rec("pick", self.now, self.now + dur, [s.i, self.tasks[tid][6], int(ok), pkg, int(o), self.o_red.get(o, -1)])
        s.first_item = False
        s.arm_busy = True
        s.busy_t += dur
        self.push(self.now + dur, self.on_unit, tid)

    def on_unit(self, tid):
        self.count("picking")
        task = self.tasks[tid]
        s = self.st[task[1]]
        s.arm_busy = False
        s.units += 1
        task[2] -= 1
        i = task[0]
        self.o_left[i] -= 1
        if task[2] <= 0:
            s.docked.popleft()
            s.first_item = True
            r = task[4]
            self.rb_state[r] = "return"
            dur = SC.UNDOCK_S + self._sample(self.d["ret"], self.t_sto["return_mult"])
            self.rb_work[r] += dur
            if self.tw:
                self.rec("r", task[7], self.now + SC.UNDOCK_S, [r, "dock", s.i, task[6]])
                self.rec("r", self.now + SC.UNDOCK_S, self.now + dur, [r, "ret", s.i, task[6], task[5]])
            self.rb_pos[r] = task[5]
            self.push(self.now + dur, self.robot_free, r)
            self.push(self.now + SC.UNDOCK_S, self._port_free, (s.i, task[6]))
            if self.flow == "tote":
                self.st_pend[s.i] -= 1
        if self.o_left[i] == 0 and self.flow == "tote":
            if self.tw:
                self.rec("red", self.now, self.now + self.cfg.tote_transit_s, [int(i), self.o_red[i], "to_pack", s.i])
            self.push(self.now + self.cfg.tote_transit_s, self.on_red_at_pack, i)
        elif self.o_left[i] == 0:
            cyc = SC.BAG_CYCLE_S if self.t_pack["model"] == "arm" else self.t_pack["order_s"]
            start = max(self.now, s.bagger_free_at)
            s.bagger_free_at = start + cyc
            self.push(start + cyc, self.on_bag, i)
        self.arm_try(s)

    def on_red_at_pack(self, i):
        u = int(self.d["o_units"][i])
        dur = (self.cfg.pack_order_s + self.cfg.pack_unit_s * u) * (0.8 + 0.4 * self.rng.random())
        self.pack.submit(dur, self.on_packed, i)

    def on_packed(self, i):
        self.bag_done[i] = self.now
        self.counts["bags"] += 1
        if i in self.o_exc:
            self.counts["exceptions"] += 1
        red = self.o_red.pop(i)
        b = int(self.d["o_bag"][i])
        if self.tw:
            self.rec("bag", self.now, self.now, [int(i), -2, b, self.pack.done_slot])
            self.rec("red", self.now, self.now + 60, [int(i), red, "return", self.pack.done_slot])
        self.push(self.now + 60, self.on_red_back, red)     # 빈 레드 토트 복귀 라인
        self.push(self.now + self.cfg.box_conveyor_s, self._to_sort_ev, (i, b))

    def on_red_back(self, red):
        heapq.heappush(self.red_free, red)
        self.release_tote()

    def _to_sort_ev(self, ib):
        self.to_sort(*ib)

    def _port_free(self, sp):
        si, port = sp
        self.st[si].ports[port] = None
        self.try_dock(self.st[si])

    def on_bag(self, i):
        s = self.st[self.o_station.pop(i)]
        s.wip -= 1
        self.bag_done[i] = self.now
        self.counts["bags"] += 1
        if self.tw:
            self.rec("bag", self.now, self.now, [int(i), s.i, int(self.d["o_bag"][i]), -1])
        if i in self.o_exc:
            self.counts["exceptions"] += 1
        if self.t_pack.get("legacy"):
            self.to_sort(i, int(self.d["o_bag"][i]))
        else:                     # 폴리백 → 출고 컨베이어
            self.push(self.now + self.cfg.box_conveyor_s, self._to_sort_ev, (i, int(self.d["o_bag"][i])))
        self.release(s.bag)

    # ------------------------------------------------------------------ ⑤ 출고 처리
    def _departures(self) -> list[float]:
        deps = []
        for day in range(-1, 9):
            for _, _, _, dl_h in WAVES:
                deps.append(day * 86400 + dl_h * 3600 + self.cfg.depart_offset_min * 60)
        return sorted(set(deps))

    def due_dep(self, i) -> float:
        due = self.d["o_due"][i]
        if due != due:
            due = self.d["o_t"][i] + 12 * 3600
        return float(due + self.cfg.depart_offset_min * 60)

    def target_dep(self, t) -> float:
        for dep in self.departures:
            if t <= dep - 45 * 60:
                return dep
        return self.departures[-1] + 86400

    def route_of(self, i) -> int:
        return hash(int(i) * 2654435761) % self.cfg.routes

    def to_sort(self, i, b):
        if self.totepal:
            k = self.route_of(i) % len(self.chutes)
            self.chutes[k].submit(self.t_so["chute_s"], self.on_chuted, (i, b))
        elif self.pals:
            k = self.route_of(i) % len(self.pals)
            self.pals[k].submit(self.r_sort * (1.0, 1.2, 1.5)[b], self.on_sorted, (i, b))
        else:
            self.sorter.submit(self.r_sort, self.on_sorted, (i, b))

    def on_sorted(self, ib):
        i, b = ib
        self.counts["sorted"] += 1
        route = self.route_of(i)
        dep = self.target_dep(self.now)
        key = (route, dep)
        if key not in self.cages:
            self.n_cage += 1
            self.cages[key] = [0.0, [], self.n_cage]
        c = self.cages[key]
        c[0] += BAG_EQ["SML"[b]]
        c[1].append(i)
        if self.tw:
            self.rec("chute", self.now, self.now, [int(i), route, c[2], b])
        if c[0] >= self.cfg.cage_capacity:
            self.close_cage(key)

    # ---- 토트 흐름: 폴리백 → 권역 출고 토트 → (만재·마감) → 팔레타이징 로봇이 팔레트에 적층
    def on_chuted(self, ib):
        i, b = ib
        self.counts["sorted"] += 1
        route = self.route_of(i)
        key = (route, self.target_dep(self.now))
        if key not in self.totes:
            self.n_tote += 1
            self.totes[key] = [0.0, [], self.n_tote]
        tt = self.totes[key]
        tt[0] += BAG_EQ["SML"[b]]
        tt[1].append(i)
        if self.tw:
            self.rec("chute", self.now, self.now, [int(i), route, tt[2], b])
        if tt[0] >= self.cfg.tote_capacity:
            self.close_tote(key)

    def close_tote(self, key):
        tt = self.totes.pop(key, None)
        if not tt or not tt[1]:
            return
        self.counts["totes"] = self.counts.get("totes", 0) + 1
        route, dep = key
        if key not in self.tpal:
            self.n_cage += 1
            self.tpal[key] = [0, [], self.n_cage, 0, False]
        self.tpal[key][3] += 1
        if self.tw:
            self.rec("otote", self.now, self.now, [tt[2], route, dep, len(tt[1]), round(tt[0], 1), self.tpal[key][2]])
        k = route % len(self.pals)
        self.pals[k].submit(self.r_sort, self.on_tote_placed, (tt[2], key, tt[1]))

    def on_tote_placed(self, arg):
        tid, key, orders = arg
        pl = self.tpal.get(key)
        if pl is None:                      # 앞 팔레트가 만재로 닫힌 뒤 도착한 토트 → 새 팔레트
            self.n_cage += 1
            pl = self.tpal[key] = [0, [], self.n_cage, 1, False]
        pl[0] += 1
        pl[3] -= 1
        pl[1].extend(orders)
        if self.tw:
            self.rec("tplace", self.now, self.now, [tid, key[0], pl[2], pl[0]])
        if pl[0] >= self.cfg.totes_per_pallet or (pl[4] and pl[3] <= 0):
            self.close_tpal(key)

    def close_tpal(self, key):
        pl = self.tpal.pop(key, None)
        if not pl:
            return
        if pl[3] > 0:                       # 아직 적층 대기 토트가 있으면 같은 키로 새 팔레트를 이어 받는다
            self.n_cage += 1
            self.tpal[key] = [0, [], self.n_cage, pl[3], pl[4]]
        if not pl[1]:
            return
        self.counts["cages"] += 1
        if self.tw:
            self.rec("cage", self.now, self.now, [pl[2], key[0], key[1], pl[0]])
        self.mover.submit(self.move_s, self.on_moved, [key[1], pl[1], self.now, pl[2]])

    def close_cage(self, key):
        c = self.cages.pop(key, None)
        if not c or not c[1]:
            return
        self.counts["cages"] += 1
        if self.tw:
            self.rec("cage", self.now, self.now, [c[2], key[0], key[1], round(c[0], 1)])
        self.mover.submit(self.move_s, self.on_moved, [key[1], c[1], self.now, c[2]])

    def on_cutoff(self, dep):
        for key in [k for k in self.cages if k[1] == dep]:
            self.close_cage(key)
        if self.totepal:
            for key in [k for k in self.totes if k[1] == dep]:
                self.close_tote(key)
            for key in [k for k in self.tpal if k[1] == dep]:
                self.tpal[key][4] = True
                if self.tpal[key][3] <= 0:
                    self.close_tpal(key)

    def on_moved(self, cage):
        if self.now >= cage[0]:          # 랩핑을 마쳤을 때 이미 트럭이 떠났으면 다음 출차로
            cage[0] = self.target_dep(self.now)
        dep = cage[0]
        if dep in self.dock_open:
            self.loader.submit(self.r_load, self.on_loaded, cage)
        else:
            self.staged.setdefault(dep, []).append(cage)

    def on_dock_open(self, dep):
        self.dock_open.add(dep)
        for cage in self.staged.pop(dep, []):
            self.loader.submit(self.r_load, self.on_loaded, cage)

    def on_loaded(self, cage):
        dep = cage[0]
        if self.now <= dep:
            self.counts["shipped_cages"] += 1
            if self.tw:
                self.rec("ship", self.now, dep, [cage[3], dep])
            for i in cage[1]:
                self.ship[i] = dep
            self.cage_log.append((cage[2], self.now, dep))
        else:          # 트럭 출발 후 상차 완료 → 다음 출차로
            cage[0] = self.target_dep(self.now)
            self.on_moved(cage)

    def on_depart(self, dep):
        self.dock_open.discard(dep)
        # 상차 대기 중인 이 출차분 케이지는 다음 출차로 이월
        moved = []
        keep = deque()
        for item in self.loader.q:
            if item[3][0] == dep:
                moved.append(item[3])
            else:
                keep.append(item)
        self.loader.q = keep
        for cage in moved:
            cage[0] = self.target_dep(self.now)
            self.on_moved(cage)

    # ------------------------------------------------------------------ 입고
    def _schedule_inbound(self, t0, t1):
        d = self.d
        auto_units = d["o_units"][d["o_auto"]].sum() / 7.0
        units_day = auto_units * self.cfg.inbound_factor
        pallets = int(round(units_day / (self.cfg.units_per_case * self.cfg.cases_per_pallet)))
        if self.new_in:
            self._schedule_trucks(t0, t1, pallets)
            return
        h0, h1 = self.cfg.inbound_hours
        for day in range(int(t0 // 86400), int(t1 // 86400) + 1):
            for k in range(pallets):
                t = day * 86400 + (h0 + (h1 - h0) * (k + 0.5) / max(pallets, 1)) * 3600
                if t0 <= t < t1:
                    self.push(t, self.on_pallet, None)

    def _schedule_trucks(self, t0, t1, pallets):
        h0, h1 = self.cfg.inbound_hours
        n_tr = max(1, math.ceil(pallets / max(1, self.cfg.pallets_per_truck)))
        for day in range(int(t0 // 86400), int(t1 // 86400) + 1):
            left = pallets
            for k in range(n_tr):
                n = min(left, self.cfg.pallets_per_truck)
                left -= n
                t = day * 86400 + (h0 + (h1 - h0) * (k + 0.5) / n_tr) * 3600
                if t0 <= t < t1 and n > 0:
                    self.push(t, self.on_truck, (k % max(1, self.cfg.in_docks), n))

    def on_truck(self, dn):
        dock, n = dn
        self.n_truck += 1
        if self.tw:
            self.rec("truck", self.now, self.now, [self.n_truck, dock, n])
        for _ in range(n):
            self.counts["pallets"] += 1
            self.n_pallet += 1
            if self.tw:
                self.rec("pallet", self.now, self.now, [self.n_pallet, dock, self.n_truck])
            self.unload.submit(self.r_unload, self.on_unloaded_new, (self.n_pallet, dock))

    def on_unloaded_new(self, pd_):
        pid = pd_[0]
        line = pid % self.L
        for _ in range(self.cfg.cases_per_pallet):
            self.depal[line].submit(self.cfg.depal_case_s, self.on_depal, (pid, line))

    def on_depal(self, pl):
        pid, line = pl
        dur = self.r_decant * (0.85 + 0.3 * self.rng.random())
        self.decs[line].submit(dur, self.on_case_new, (pid, line))

    def on_case_new(self, pl):
        pid, line = pl
        cell = line + self.decs[line].done_slot * self.L
        self.counts["cases"] += 1
        if self.tw:
            self.rec("case", self.now, self.now, [pid, cell])
        self.cell_fill[cell] += self.cfg.units_per_case
        while self.cell_fill[cell] >= self.cfg.units_per_bin:
            self.cell_fill[cell] -= self.cfg.units_per_bin
            self.cell_full[cell] += 1
        c = self.cell_rb[cell]
        if c is not None and c[2] is not None and self.cell_full[cell] > 0:
            self._cell_depart(cell)
        else:
            self._cell_need(cell)

    def on_pallet(self, _):
        self.counts["pallets"] += 1
        self.n_pallet += 1
        if self.tw:
            self.rec("pallet", self.now, self.now, [self.n_pallet])
        self.unload.submit(self.r_unload, self.on_unloaded, self.n_pallet)

    def on_unloaded(self, pid):
        for _ in range(self.cfg.cases_per_pallet):
            self.decant.submit(self.r_decant, self.on_case, pid)

    def on_case(self, _):
        self.counts["cases"] += 1
        self.case_units += self.cfg.units_per_case
        while self.case_units >= self.cfg.units_per_bin:
            self.case_units -= self.cfg.units_per_bin
            self.put_q.append((self.now, -1))
        self.dispatch()

    # ------------------------------------------------------------------ 스냅샷(3D·스카다)
    def on_snap(self, _):
        rs = {}
        for v in self.rb_state:
            rs[v] = rs.get(v, 0) + 1
        st = []
        for s in self.st:
            state = 3 if not s.active else (0 if s.arm_busy else (1 if not s.docked else 2))
            st.append((state, len(s.waiting) + s.docking, s.wip))
        self.snap.append({
            "t": self.now, "rb": rs, "st": st,
            "q": {"inbound": len(self.unload.q),
                  "decant": len(self.decant.q) + sum(len(p.q) for p in self.depal + self.decs),
                  "storage": len(self.pick_q) + len(self.put_q),
                  "packing": sum(len(q) for q in self.pool_o), "na_line": len(self.na.q), "pack_desk": len(self.pack.q),
                  "sortation": sum(len(p.q) for p in (self.pals or [self.sorter]) + self.chutes) + len(self.mover.q),
                  "shipping": len(self.loader.q) + sum(len(v) for v in self.staged.values())},
            "busy": {"inbound": (self.unload.busy, self.unload.servers),
                     "decant": (sum(p.busy for p in self.decs), sum(p.servers for p in self.decs)) if self.decs
                     else (self.decant.busy, self.decant.servers), "pack_desk": (self.pack.busy, self.pack.servers),
                     "storage": (self.n_rb - len(self.idle_rb), self.n_rb),
                     "packing": (sum(s.arm_busy for s in self.st), sum(s.active for s in self.st)),
                     "sortation": (sum(p.busy for p in (self.pals or [self.sorter])), sum(p.servers for p in (self.pals or [self.sorter]))),
                     "chute": (sum(p.busy for p in self.chutes), sum(p.servers for p in self.chutes)),
                     "shipping": (self.loader.busy, self.loader.servers),
                     "na": (self.na.busy, self.na.servers), "mover": (self.mover.busy, self.mover.servers),
                     "depal": (sum(p.busy for p in self.depal), sum(p.servers for p in self.depal)),
                     "chargers": (self.cfg.chargers - len(self.ch_slots), self.cfg.chargers) if self.t_sto.get("battery") else (0, 0)},
            "put_q": len(self.put_q), "pick_q": len(self.pick_q),
            "staged": sum(len(v) for v in self.staged.values()), "open_cages": len(self.cages),
            "red_free": len(self.red_free),
        })


# =========================================================================== 결과
def results(sim: CenterSim) -> dict:
    cfg, d = sim.cfg, sim.d
    day = cfg.report_day
    sel = np.where((d["o_date"] == day) & (d["o_t"] >= ts(cfg.start)) & (d["o_t"] < sim.t_end))[0]
    auto = sel[d["o_auto"][sel]]
    na = sel[~d["o_auto"][sel]]

    def pack_ok(ids):
        n = len(ids)
        if not n:
            return None
        ok = sum(1 for i in ids if i in sim.bag_done and sim.bag_done[i] <= d["o_due"][i])
        return round(100 * ok / n, 1)

    def ship_ok(ids):
        n = len(ids)
        if not n:
            return None
        ok = sum(1 for i in ids if i in sim.ship and sim.ship[i] <= sim.due_dep(i))
        return round(100 * ok / n, 1)

    last_bag = max((sim.bag_done[i] for i in auto if i in sim.bag_done), default=None)
    unfinished = sum(1 for i in auto if i not in sim.bag_done)
    # 영역별 대기(시간대별)
    rows = [{"zone": z, "hour": h, "wait_min": round(w / max(n, 1) / 60, 2), "jobs": n}
            for (z, h), (w, n) in sim.hour_wait.items()]
    hw = pd.DataFrame(rows)
    util = {}
    groups = [("inbound", [sim.unload]), ("decant", sim.decs or [sim.decant]), ("depal", sim.depal),
              ("sortation", sim.pals or [sim.sorter]), ("chute", sim.chutes), ("cage_mover", [sim.mover]), ("shipping", [sim.loader]),
              ("na_line", [sim.na]), ("pack_desk", [sim.pack])]
    for name, ps in groups:
        st_ = [p.stats() for p in ps]
        b, s = sum(x[0] for x in st_), sum(x[1] for x in st_)
        util[name] = round(100 * b / s, 1) if s else None
    snaps = pd.DataFrame([{"t": x["t"], **{f"q_{k}": v for k, v in x["q"].items()},
                           **{f"u_{k}": (min(100.0, 100 * v[0] / v[1]) if v[1] else 0) for k, v in x["busy"].items()}}
                          for x in sim.snap])
    return {
        "name": cfg.name, "report_day": day, "flow": sim.flow,
        "orders": int(len(sel)), "auto_orders": int(len(auto)), "na_orders": int(len(na)),
        "pack_on_time_pct": pack_ok(auto), "ship_on_time_pct_auto": ship_ok(auto),
        "ship_on_time_pct_na": ship_ok(na) if cfg.na_line else None,
        "ship_on_time_pct_all": ship_ok(np.concatenate([auto, na]) if cfg.na_line else auto),
        "last_bag": clock(last_bag) if last_bag else None, "unfinished": int(unfinished),
        "exceptions": int(sum(1 for i in auto if i in sim.o_exc)),
        "counts": sim.counts, "util_pct": util,
        "putaway_wait_min_avg": round(float(np.mean(sim.put_lat)) / 60, 1) if sim.put_lat else 0.0,
        "hour_wait": hw, "snaps": snaps,
        "throughput": _thr_hourly(sim.thr),
    }


def _thr_hourly(thr: dict) -> pd.DataFrame:
    h: dict = {}
    for (k, m), n in thr.items():
        h[(k, m // 60)] = h.get((k, m // 60), 0) + n
    return pd.DataFrame([{"proc": k, "hour": hh, "n": n} for (k, hh), n in h.items()], columns=["proc", "hour", "n"])


def bottlenecks(res: dict, min_wait: float = 2.0) -> pd.DataFrame:
    """시간대별 병목 = 평균 대기(분)가 가장 긴 영역 (min_wait 분 이상일 때만)."""
    hw = res["hour_wait"]
    if hw.empty:
        return pd.DataFrame()
    piv = hw.pivot_table(index="hour", columns="zone", values="wait_min", aggfunc="max").fillna(0)
    out = []
    for h, row in piv.iterrows():
        z = row.idxmax()
        out.append({"hour": h, "time": clock(h * 3600), "bottleneck": z if row[z] >= min_wait else "",
                    "wait_min": round(row[z], 1), **{f"w_{k}": round(v, 1) for k, v in row.items()}})
    return pd.DataFrame(out)


def simulate(cfg: CenterCfg, progress=None, trace: tuple | None = None) -> tuple[CenterSim, dict]:
    sim = CenterSim(cfg, trace).run(progress)
    return sim, results(sim)
