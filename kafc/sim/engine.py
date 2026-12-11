"""이산사건 시뮬레이션 엔진 — 부록 A 표준 규칙 R4~R9 (S0·S1·S2·G35).

구조
  - 우선순위 큐(heapq)에 (시각, 순번, 사건, 인자)를 넣고 시각 순으로 처리한다.
  - 로봇 이동은 '배정 → 빈 → 반출 → 스테이션 도착'을 한 사건으로 묶는다(중간에 개입하는 규칙이 없음).
  - 로봇팔은 상품 1개 단위로 '집기 완료 / 3회 실패 / 투입 완료' 사건을 만든다.
  - 상태 시간(로봇팔·로봇·충전기·대기열)은 1시간 단위 버킷에 누적해 KPI에 쓴다.
  - S2: 로봇팔 정지 사유(arm_stops)·폴리배거 정지 사유(bag_stops) 집합으로 설비 정지를 표현한다.
    사유가 하나라도 남아 있으면 정지, 모두 풀리면 재개. 정지 구간은 stop_log에 남긴다.
"""
from __future__ import annotations

import heapq
import math
from collections import deque

import numpy as np

from ..config import FLOOR_A, FLOOR_V, LIFT_A, LIFT_V, MOUNT_S, PACKAGING_TYPES, TURN_S
from ..rules import charger_point, station_point, travel_time_vec
from . import config as C
from .config import SimConfig
from .data import BAG_IDX, SimData, SimEvents, load_events

# ---------------------------------------------------------------- 사건 종류
(EV_ORDER, EV_AT_STATION, EV_DOCKED, EV_PICKED, EV_FAILED, EV_ARM_READY, EV_INSERTED,
 EV_BAG_DONE, EV_PORT_FREE, EV_TASK_END, EV_AT_CHARGER, EV_CHARGED, EV_STAFF_DONE,
 EV_SHIFT, EV_ARM_FAULT, EV_ARM_RESUME, EV_BAG_RESUME, EV_ROBOT_FAULT, EV_ROBOT_RESUME,
 EV_PREEMPT) = range(20)

# 상태 코드
ARM_BUSY, ARM_SUPPLY, ARM_BAGWAIT, ARM_STOP = range(4)
ARM_STATES = ["가동", "공급대기", "bag대기", "정지"]
RB_WORK, RB_CHARGE, RB_IDLE, RB_FAULT = range(4)
ROBOT_STATES = ["작업", "충전", "유휴", "고장"]

# 정지 사유 → 보고용 원인(R10 설비 정지시간: 롤, 잼, 로봇팔 고장, 패드)
STOP_CAUSE = {"roll": "롤", "splice": "롤", "roll_pre": "롤", "jam": "잼",
              "arm_fault": "로봇팔고장", "pad": "패드", "pad_pre": "패드"}

_FV2A = FLOOR_V * FLOOR_V / FLOOR_A
_LV2A = LIFT_V * LIFT_V / LIFT_A


def _leg(d: float, v: float, a: float, v2a: float) -> float:
    if d <= 1e-9:
        return 0.0
    return 2.0 * math.sqrt(d / a) if d < v2a else d / v + v / a


def travel(x1, y1, z1, r1, x2, y2, z2, r2) -> float:
    """R3 이동시간(스칼라·고속판). rules.travel_time_vec과 같은 식."""
    dx = abs(x1 - x2)
    if y1 > 0 and y2 > 0 and dx < 1e-9:
        segs = (abs(y1 - y2),)
    else:
        segs = (y1, dx, y2)
    t, n = 0.0, 0
    for s in segs:
        if s > 1e-9:
            t += _leg(s, FLOOR_V, FLOOR_A, _FV2A)
            n += 1
    if n > 1:
        t += TURN_S * (n - 1)
    if r1:
        t += _leg(z1, LIFT_V, LIFT_A, _LV2A) + MOUNT_S
    if r2:
        t += _leg(z2, LIFT_V, LIFT_A, _LV2A) + MOUNT_S
    return t


def is_night(t: float) -> bool:
    h = (t % 86400) / 3600
    return not (C.DAY_SHIFT[0] <= h < C.DAY_SHIFT[1])


class HourAcc:
    """1시간 버킷 누적기: arr[hour, col] += 겹친 초 × w."""

    def __init__(self, ncol: int, hours: int = 24 * 16):
        self.a = np.zeros((hours, ncol))

    def add(self, col: int, t0: float, t1: float, w: float = 1.0) -> None:
        if t1 <= t0:
            return
        a = self.a
        while t0 < t1:
            h = int(t0 // 3600)
            if h >= a.shape[0]:
                self.a = a = np.vstack([a, np.zeros_like(a)])
            e = min(t1, (h + 1) * 3600.0)
            a[h, col] += (e - t0) * w
            t0 = e


class AttemptSampler:
    """상품 1개의 파지 결과: (시도 횟수, 성공 여부). 난수 시드 고정."""

    def __init__(self, p_by_pkg: list[float], seed: int):
        self.p = p_by_pkg
        self.rng = np.random.default_rng(seed)
        self.buf = self.rng.random(1 << 20)
        self.i = 0

    def _u(self) -> float:
        if self.i >= len(self.buf):
            self.buf = self.rng.random(1 << 20)
            self.i = 0
        u = self.buf[self.i]
        self.i += 1
        return u

    def __call__(self, pkg: int) -> tuple[int, bool]:
        p = self.p[pkg]
        for k in range(1, C.MAX_TRIES + 1):
            if self._u() < p:
                return k, True
        return C.MAX_TRIES, False


class Station:
    __slots__ = ("i", "slot", "bag", "bag_name", "x", "wip", "seq", "dock_ptr", "pending", "arrived",
                 "ports_free", "docked", "arm_busy", "holding", "held_order", "arm_state",
                 "arm_since", "bag_busy", "bags_used", "units", "first_item", "q_since", "tries",
                 "arm_stops", "bag_stops", "stop_since", "arm_fault_q", "pad_used", "roll_cap",
                 "roll_left", "has_spare", "jams", "jam_ptr", "pending_cycle")

    def __init__(self, i: int, slot: str, bag: str):
        self.i, self.slot, self.bag, self.bag_name = i, slot, BAG_IDX[bag], bag
        self.x = station_point(slot).x
        self.wip = 0
        self.seq: list[int] = []            # 도킹 순서(작업 id)
        self.dock_ptr = 0
        self.pending: deque[int] = deque()  # 아직 로봇 미배정 작업(같은 순서)
        self.arrived: set[int] = set()      # 도착했지만 도킹 전
        self.ports_free = C.N_PORTS
        self.docked: deque[int] = deque()   # 로봇팔에 제시된 빈(도킹 순서)
        self.arm_busy = False
        self.holding = False
        self.held_order = -1
        self.arm_state = ARM_SUPPLY
        self.arm_since = 0.0
        self.bag_busy = False
        self.bags_used = 0
        self.units = 0
        self.first_item = True
        self.q_since = 0.0
        self.tries = 0
        # S2
        self.arm_stops: set[str] = set()
        self.bag_stops: set[str] = set()
        self.stop_since: dict[str, float] = {}
        self.arm_fault_q: deque[str] = deque()  # 발생했지만 아직 반영 전인 로봇팔 고장(복구유형)
        self.pad_used = 0
        self.roll_cap = C.ROLL_CAPACITY[bag]
        self.roll_left = self.roll_cap
        self.has_spare = False
        self.jams: list = []
        self.jam_ptr = 0
        self.pending_cycle = -1


class Simulator:
    def __init__(self, cfg: SimConfig, data: SimData, sampler=None, events: SimEvents | None = None):
        self.cfg, self.d = cfg, data
        self.s2 = cfg.events_on
        sw = cfg.policy.get("smaller_wip")
        self.smaller_wip = cfg.wip if sw is None else int(sw)
        arm = cfg.arm_params()
        self.att_s = [arm.vision[p] + arm.grasp[p] for p in PACKAGING_TYPES]
        # what-if: 파지 1회 실패확률 배수(예: 1.5 → PoC보다 50% 더 자주 실패)
        fm = float(cfg.policy.get("p_fail_mult", 1.0))
        p_list = [max(0.0, 1 - (1 - arm.p[p]) * fm) for p in PACKAGING_TYPES]
        self.sample = sampler or AttemptSampler(p_list, cfg.seed)

        self.heap: list = []
        self.n_ev = 0
        self.now = 0.0

        # 스테이션 (슬롯 번호 순)
        slots = sorted(cfg.stations, key=lambda s: int(s[1:]))
        self.st = [Station(i, s, cfg.stations[s]) for i, s in enumerate(slots)]
        self.st_by_slot = {s.slot: s for s in self.st}
        for s in self.st:
            s.has_spare = bool(cfg.splicer)
            # what-if: 롤 용량 배수(예: 0.8 → 롤당 bag 수 20% 감소)
            s.roll_cap = s.roll_left = int(s.roll_cap * float(cfg.policy.get("roll_cap_mult", 1.0)))

        # 주문 상태
        n = data.n_orders
        self.o_station = np.full(n, -1)
        self.o_intake = np.full(n, np.nan)
        self.o_left = np.full(n, np.nan)       # 스테이션을 떠난 시각(bag 배출/예외 전환)
        self.o_done = np.full(n, np.nan)       # 완료 시각
        self.o_processed = np.zeros(n, dtype=int)
        self.o_inserted = np.zeros(n, dtype=int)
        self.o_exception = np.zeros(n, dtype=bool)
        self.pool = [deque(), deque(), deque()]   # bag 크기별 대기 주문(접수 순)
        self.n_done = 0

        # 작업(주문 라인 1개 = 작업 1개)
        self.t_order: list[int] = []
        self.t_line: list[int] = []
        self.t_station: list[int] = []
        self.t_bin: list[int] = []
        self.t_robot: list[int] = []
        self.t_left: list[int] = []            # 로봇팔에서 남은 상품 수
        self.t_times: list[list] = []          # [배정, 빈 도착, 스테이션 도착, 도킹 시작, 언도킹 시작, 종료]

        # 빈
        self.bin_locked = np.zeros(len(data.bin_id), dtype=bool)
        self._bin_rank: dict[tuple[int, int], np.ndarray] = {}

        # 로봇
        R = cfg.n_robots + cfg.rented_robots
        self.n_rb = R
        self.rx = np.array([station_point(f"P{(k % 20) + 1}").x for k in range(R)])
        self.ry = np.zeros(R)
        self.rz = np.zeros(R)
        self.rrack = np.zeros(R, dtype=bool)
        self.r_idle = np.ones(R, dtype=bool)
        self.r_batt = np.full(R, C.BATTERY_FULL_S)
        self.r_task_start = np.zeros(R)
        self.r_state = np.full(R, RB_IDLE)
        self.r_since = np.zeros(R)
        self.r_fault_q: list[deque] = [deque() for _ in range(R)]
        self.r_faulted = np.zeros(R, dtype=bool)
        self.n_idle = R

        # 충전기
        self.ch_slots = sorted(cfg.chargers, key=lambda s: int(s[1:]))
        self.ch_x = np.array([charger_point(c).x for c in self.ch_slots])
        self.ch_count = np.zeros(len(self.ch_slots), dtype=int)   # 충전 중 + 대기(이동 포함)
        self.ch_busy = np.zeros(len(self.ch_slots), dtype=bool)
        self.ch_queue = [deque() for _ in self.ch_slots]
        self.ch_since = np.zeros(len(self.ch_slots))

        # 인력
        self.staff_busy = 0
        self.staff_q: list[list] = []          # [우선순위, 발생 시각, 순번, 종류, 인자]
        self.staff_jobs: list = []             # (종류, 인자, 발생, 시작, 종료)
        self.staff_requests: list = []         # (종류, 인자, 발생)

        # S2 이벤트표
        self.events = events
        if self.s2 and self.events is None:
            self.events = load_events(R, [s.slot for s in self.st])
        if self.s2:
            for slot, lst in self.events.jams.items():
                self.st_by_slot[slot].jams = lst

        # 통계
        self.acc_arm = HourAcc(4)
        self.acc_robot = HourAcc(4)
        self.acc_charger = HourAcc(1)
        self.acc_queue = HourAcc(len(self.st))
        self.acc_units = HourAcc(len(self.st))
        self.stop_log: list = []               # (스테이션, 사유, 시작, 종료)
        self.auto_recoveries: list = []        # (종류, 인자, 시각)
        self.arm_log: list = [] if cfg.record_log else None   # (스테이션, 시각, 상태)
        self.charge_log: list = [] if cfg.record_log else None
        self.fault_log: list = [] if cfg.record_log else None  # (로봇, 시작, 종료)

    # ============================================================ 공통
    def push(self, t: float, ev: int, a=None, b=None) -> None:
        self.n_ev += 1
        heapq.heappush(self.heap, (t, self.n_ev, ev, a, b))

    def set_arm(self, s: Station, state: int) -> None:
        if s.arm_state == state:
            return
        self.acc_arm.add(s.arm_state, s.arm_since, self.now)
        s.arm_state, s.arm_since = state, self.now
        if self.arm_log is not None:
            self.arm_log.append((s.i, self.now, state))

    def set_robot(self, r: int, state: int) -> None:
        self.acc_robot.add(int(self.r_state[r]), self.r_since[r], self.now)
        self.r_state[r], self.r_since[r] = state, self.now

    def queue_changed(self, s: Station, before: int) -> None:
        self.acc_queue.add(s.i, s.q_since, self.now, before)
        s.q_since = self.now

    def count_unit(self, s: Station) -> None:
        h = int(self.now // 3600)
        a = self.acc_units
        while h >= a.a.shape[0]:
            a.a = np.vstack([a.a, np.zeros_like(a.a)])
        a.a[h, s.i] += 1
        s.units += 1

    # ============================================================ 실행
    def run(self, until: float = 24 * 3600 * 14, progress=None) -> "Simulator":
        d = self.d
        for o in range(d.n_orders):
            self.heap.append((d.order_t[o], o - d.n_orders, EV_ORDER, o, None))
        heapq.heapify(self.heap)
        for day in range(15):
            for h in C.DAY_SHIFT:
                self.push(day * 86400.0 + h * 3600, EV_SHIFT)
        if self.s2:
            for t, k, rec in self.events.robot:
                self.push(t, EV_ROBOT_FAULT, int(k), rec)
            for t, slot, rec in self.events.arm:
                self.push(t, EV_ARM_FAULT, self.st_by_slot[slot].i, rec)
            for day in range(15):
                for h in self.cfg.policy.get("preempt_hours", []):
                    self.push(day * 86400.0 + h * 3600, EV_PREEMPT)
        return self.loop(until, progress)

    def loop(self, until: float = 24 * 3600 * 14, progress=None) -> "Simulator":
        d = self.d
        handlers = {
            EV_ORDER: self.on_order, EV_AT_STATION: self.on_at_station, EV_DOCKED: self.on_docked,
            EV_PICKED: self.on_picked, EV_FAILED: self.on_failed, EV_ARM_READY: self.on_arm_ready,
            EV_INSERTED: self.on_inserted, EV_BAG_DONE: self.on_bag_done,
            EV_PORT_FREE: self.on_port_free, EV_TASK_END: self.on_task_end,
            EV_AT_CHARGER: self.on_at_charger, EV_CHARGED: self.on_charged,
            EV_STAFF_DONE: self.on_staff_done, EV_SHIFT: self.on_shift,
            EV_ARM_FAULT: self.on_arm_fault, EV_ARM_RESUME: self.on_arm_resume,
            EV_BAG_RESUME: self.on_bag_resume, EV_ROBOT_FAULT: self.on_robot_fault,
            EV_ROBOT_RESUME: self.on_robot_resume, EV_PREEMPT: self.on_preempt,
        }
        total = d.n_orders
        next_report = 86400.0
        heap = self.heap
        while heap and self.n_done < total:
            t, _, ev, a, b = heapq.heappop(heap)
            if t > until:
                break
            self.now = t
            handlers[ev](a, b)
            if progress and t >= next_report:
                progress(t, self.n_done, total)
                next_report += 86400.0
        self.close()
        return self

    def close(self) -> None:
        """종료 시점까지 상태 시간 마감."""
        for s in self.st:
            self.acc_arm.add(s.arm_state, s.arm_since, self.now)
            self.acc_queue.add(s.i, s.q_since, self.now, len(s.arrived))
            for cause, t0 in s.stop_since.items():
                self.stop_log.append((s.slot, cause, t0, self.now))
        for r in range(self.n_rb):
            self.acc_robot.add(int(self.r_state[r]), self.r_since[r], self.now)
        for c in range(len(self.ch_slots)):
            if self.ch_busy[c]:
                self.acc_charger.add(0, self.ch_since[c], self.now)

    # ============================================================ R6 주문 투입
    def on_order(self, o, _):
        self.pool[self.d.order_bag[o]].append(o)
        self.dispatch()

    def pull(self, bag: int, wip: int = 0) -> int:
        if self.pool[bag]:
            return self.pool[bag].popleft()
        # 정책: 작은 bag 주문은 WIP가 smaller_wip 미만일 때만 가져온다(큰 bag 주문용 자리 예약).
        #       표준 규칙(R6)은 제한 없음(= WIP 상한까지), 0이면 작은 bag 주문을 아예 가져오지 않음.
        if wip >= self.smaller_wip:
            return -1
        best, best_key = -1, None
        for b in range(bag):                   # 더 작은 bag이 필요한 주문 중 가장 먼저 접수된 것
            if self.pool[b]:
                o = self.pool[b][0]
                key = (self.d.order_t[o], o)
                if best_key is None or key < best_key:
                    best, best_key = b, key
        return self.pool[best].popleft() if best >= 0 else -1

    def dispatch(self) -> None:
        created = False
        for s in self.st:                      # 슬롯 번호 순
            while s.wip < self.cfg.wip:
                o = self.pull(s.bag, s.wip)
                if o < 0:
                    break
                self.intake(s, o)
                created = True
        if created:
            self.try_assign()

    def intake(self, s: Station, o: int) -> None:
        d = self.d
        s.wip += 1
        self.o_station[o] = s.i
        self.o_intake[o] = self.now
        for li in range(d.order_line0[o], d.order_line1[o]):
            tid = len(self.t_order)
            self.t_order.append(o)
            self.t_line.append(li)
            self.t_station.append(s.i)
            self.t_bin.append(-1)
            self.t_robot.append(-1)
            self.t_left.append(int(d.line_qty[li]))
            self.t_times.append([math.nan] * 6)
            s.seq.append(tid)
            s.pending.append(tid)

    # ============================================================ R4 로봇 배정
    def bins_ranked(self, sku: int, s: Station) -> np.ndarray:
        key = (sku, s.i)
        r = self._bin_rank.get(key)
        if r is None:
            bins = self.d.sku_bins.get(sku, np.empty(0, dtype=int))
            tt = travel_time_vec(self.d.bin_x[bins], self.d.bin_y[bins], self.d.bin_z[bins], True,
                                 s.x, 0.0, 0.0, False)
            r = bins[np.argsort(tt, kind="stable")]   # 동률이면 bin_id 순(입력이 bin_id 순)
            self._bin_rank[key] = r
        return r

    def try_assign(self) -> None:
        if self.n_idle == 0:
            return
        blocked = set()
        while self.n_idle > 0:
            best = None
            for s in self.st:
                if s.pending and s.i not in blocked:
                    if best is None or s.pending[0] < best.pending[0]:
                        best = s
            if best is None:
                return
            tid = best.pending[0]
            sku = int(self.d.line_sku[self.t_line[tid]])
            b = -1
            for cand in self.bins_ranked(sku, best):
                if not self.bin_locked[cand]:
                    b = int(cand)
                    break
            if b < 0:
                blocked.add(best.i)            # 같은 스테이션 뒤 작업도 대기
                continue
            best.pending.popleft()
            self.start_task(tid, best, b)

    def start_task(self, tid: int, s: Station, b: int) -> None:
        d = self.d
        bx, by, bz = d.bin_x[b], d.bin_y[b], d.bin_z[b]
        idle = np.flatnonzero(self.r_idle)
        tt = travel_time_vec(self.rx[idle], self.ry[idle], self.rz[idle], self.rrack[idle],
                             bx, by, bz, True)
        k = int(np.argmin(tt))                 # 동률이면 번호가 작은 로봇
        r = int(idle[k])
        self.r_idle[r] = False
        self.n_idle -= 1
        self.set_robot(r, RB_WORK)
        self.r_task_start[r] = self.now
        self.bin_locked[b] = True
        self.t_bin[tid], self.t_robot[tid] = b, r
        t_bin = self.now + float(tt[k])
        t_st = t_bin + C.EXTRACT_S + travel(bx, by, bz, True, s.x, 0.0, 0.0, False)
        tm = self.t_times[tid]
        tm[0], tm[1], tm[2] = self.now, t_bin, t_st
        self.push(t_st, EV_AT_STATION, tid)

    # ============================================================ R6 도킹
    def on_at_station(self, tid, _):
        s = self.st[self.t_station[tid]]
        self.queue_changed(s, len(s.arrived))
        s.arrived.add(tid)
        self.try_dock(s)

    def try_dock(self, s: Station) -> None:
        while s.ports_free > 0 and s.dock_ptr < len(s.seq) and s.seq[s.dock_ptr] in s.arrived:
            tid = s.seq[s.dock_ptr]
            self.queue_changed(s, len(s.arrived))
            s.arrived.discard(tid)
            s.ports_free -= 1
            s.dock_ptr += 1
            self.t_times[tid][3] = self.now
            self.push(self.now + C.DOCK_S, EV_DOCKED, tid)

    def on_docked(self, tid, _):
        s = self.st[self.t_station[tid]]
        s.docked.append(tid)
        if not s.arm_busy and not s.holding:
            self.arm_start(s)

    def undock(self, s: Station, tid: int) -> None:
        self.t_times[tid][4] = self.now
        self.push(self.now + C.UNDOCK_S, EV_PORT_FREE, s.i, tid)

    def on_port_free(self, si, tid):
        s = self.st[si]
        s.ports_free += 1
        self.try_dock(s)
        # 로봇 귀환: 언도킹 종료 → 원래 로케이션 → 반입
        b = self.t_bin[tid]
        d = self.d
        t_end = self.now + travel(s.x, 0.0, 0.0, False, d.bin_x[b], d.bin_y[b], d.bin_z[b], True) + C.STORE_S
        self.push(t_end, EV_TASK_END, tid)

    # ============================================================ S2 정지 사유 관리
    def _stop_begin(self, s: Station, cause: str) -> None:
        s.stop_since.setdefault(cause, self.now)

    def _stop_end(self, s: Station, cause: str) -> None:
        t0 = s.stop_since.pop(cause, None)
        if t0 is not None:
            self.stop_log.append((s.slot, cause, t0, self.now))

    def arm_stop(self, s: Station, cause: str) -> None:
        """로봇팔 정지(손이 빈 시점에 호출되거나, 선제 교체처럼 즉시 정지 사유를 거는 경우)."""
        s.arm_stops.add(cause)
        self._stop_begin(s, cause)
        if not s.arm_busy and not s.holding:
            self.set_arm(s, ARM_STOP)

    def arm_resume(self, s: Station, cause: str) -> None:
        s.arm_stops.discard(cause)
        self._stop_end(s, cause)
        if cause in ("pad", "pad_pre"):
            s.pad_used = 0
        if not s.arm_stops:
            self.arm_start(s)

    def bag_ready(self, s: Station) -> bool:
        return not s.bag_busy and not s.bag_stops

    def bag_stop(self, s: Station, cause: str) -> None:
        s.bag_stops.add(cause)
        self._stop_begin(s, cause)

    def bag_resume(self, s: Station, cause: str) -> None:
        s.bag_stops.discard(cause)
        self._stop_end(s, cause)
        self.bag_continue(s)

    def bag_continue(self, s: Station) -> None:
        """폴리배거가 다시 열렸을 때: 미뤄진 bag 사이클 → 들고 있던 상품 투입."""
        if not self.bag_ready(s):
            return
        if s.pending_cycle >= 0:
            o, s.pending_cycle = s.pending_cycle, -1
            self.start_bag_cycle(s, o)
        elif s.holding:
            s.holding = False
            s.arm_busy = True
            self.set_arm(s, ARM_BUSY)
            self.push(self.now + C.PUT_S, EV_INSERTED, s.i, s.held_order)

    # ============================================================ R7 로봇팔
    def arm_start(self, s: Station) -> None:
        """손이 빈 시점마다 호출: 정지 판정 → 다음 상품 집기."""
        if s.arm_busy or s.holding:
            return
        if self.s2:
            if s.arm_fault_q:                  # 고장 이후 처음으로 손이 빈 시점
                rec = s.arm_fault_q.popleft()
                self.arm_stop(s, "arm_fault")
                if rec == "AUTO":
                    self.auto_recoveries.append(("arm_auto", s.slot, self.now))
                    self.push(self.now + C.ARM_AUTO_S, EV_ARM_RESUME, s.i, "arm_fault")
                else:
                    self.staff_submit("arm_tech", s.i)
            if s.pad_used >= C.PAD_LIFE_TRIES and "pad" not in s.arm_stops and "pad_pre" not in s.arm_stops:
                self.arm_stop(s, "pad")
                self.staff_submit("pad", s.i)
            if s.arm_stops:
                self.set_arm(s, ARM_STOP)
                return
        if not s.docked:
            self.set_arm(s, ARM_SUPPLY)
            return
        tid = s.docked[0]
        pkg = int(self.d.line_pkg[self.t_line[tid]])
        dur = C.SCAN_S if s.first_item else 0.0
        s.first_item = False
        n, ok = self.sample(pkg)
        s.tries += n
        s.pad_used += n
        att = self.att_s[pkg]
        s.arm_busy = True
        self.set_arm(s, ARM_BUSY)
        if ok:
            dur += (n - 1) * (att + C.RETURN_S) + att + C.TRANSFER_S
            self.push(self.now + dur, EV_PICKED, s.i, tid)
        else:
            dur += n * att + (n - 1) * C.RETURN_S   # 3회째 실패 시점
            self.push(self.now + dur, EV_FAILED, s.i, tid)

    def _item_done_in_bin(self, s: Station, tid: int) -> None:
        self.t_left[tid] -= 1
        if self.t_left[tid] == 0:
            s.docked.popleft()
            s.first_item = True
            self.undock(s, tid)

    def on_picked(self, si, tid):
        s = self.st[si]
        o = self.t_order[tid]
        self._item_done_in_bin(s, tid)       # 마지막 상품의 이송이 끝나면 언도킹 시작
        if self.bag_ready(s):
            self.push(self.now + C.PUT_S, EV_INSERTED, si, o)
        else:
            s.arm_busy = False
            s.holding = True
            s.held_order = o
            self.set_arm(s, ARM_BAGWAIT)

    def on_failed(self, si, tid):
        s = self.st[si]
        o = self.t_order[tid]
        self._item_done_in_bin(s, tid)
        self.o_exception[o] = True
        self.o_processed[o] += 1
        if self.o_processed[o] == self.d.order_items[o]:
            self.order_items_done(s, o)
        self.push(self.now + C.RETURN_S, EV_ARM_READY, si)

    def on_arm_ready(self, si, _):
        s = self.st[si]
        s.arm_busy = False
        self.arm_start(s)

    def on_inserted(self, si, o):
        s = self.st[si]
        self.count_unit(s)
        self.o_inserted[o] += 1
        self.o_processed[o] += 1
        if self.o_processed[o] == self.d.order_items[o]:
            self.order_items_done(s, o)
        s.arm_busy = False
        self.arm_start(s)

    def on_arm_fault(self, si, rec):
        s = self.st[si]
        s.arm_fault_q.append(rec)
        if not s.arm_busy and not s.holding:   # 유휴 중이면 즉시
            self.arm_start(s)

    def on_arm_resume(self, si, cause):
        self.arm_resume(self.st[si], cause)

    # ============================================================ R8 폴리배거
    def order_items_done(self, s: Station, o: int) -> None:
        if self.o_inserted[o] > 0:
            if s.bag_stops:                    # (선제 교체 등으로) 폴리배거가 멈춰 있으면 재개 후 사이클
                s.pending_cycle = o
            else:
                self.start_bag_cycle(s, o)
        else:                                  # 하나도 못 넣음 → bag 없이 예외 전환
            self.order_leaves(s, o)

    def start_bag_cycle(self, s: Station, o: int) -> None:
        s.bag_busy = True
        self.push(self.now + C.BAG_CYCLE_S, EV_BAG_DONE, s.i, o)

    def on_bag_done(self, si, o):
        s = self.st[si]
        s.bags_used += 1
        s.bag_busy = False
        if self.s2:
            s.roll_left -= 1
            while s.jam_ptr < len(s.jams) and s.jams[s.jam_ptr][0] <= s.bags_used:
                n, rec = s.jams[s.jam_ptr]
                s.jam_ptr += 1
                if n != s.bags_used:
                    continue
                self.bag_stop(s, "jam")
                if rec == "AUTO":
                    self.auto_recoveries.append(("jam_auto", s.slot, self.now))
                    self.push(self.now + C.JAM_AUTO_S, EV_BAG_RESUME, s.i, "jam")
                else:
                    self.staff_submit("jam_tech", s.i)
            if s.roll_left <= 0:
                self.roll_out(s)
        self.order_leaves(s, o)
        self.bag_continue(s)

    def roll_out(self, s: Station) -> None:
        """롤 소진(그 bag 배출 직후)."""
        if self.cfg.splicer and s.has_spare:
            self.splice(s)
        else:
            self.bag_stop(s, "roll")
            if self.cfg.splicer:               # 예비 롤도 없음 → 재장전 작업을 정지 해소(1순위)로 격상
                for job in self.staff_q:
                    if job[3] == "reload" and job[4] == s.i:
                        job[0] = 1
            else:
                self.staff_submit("roll", s.i)

    def splice(self, s: Station) -> None:
        s.has_spare = False
        s.roll_left = s.roll_cap
        self.bag_stop(s, "splice")
        self.push(self.now + C.SPLICE_SWITCH_S, EV_BAG_RESUME, s.i, "splice")
        self.staff_submit("reload", s.i)

    def on_bag_resume(self, si, cause):
        self.bag_resume(self.st[si], cause)

    def order_leaves(self, s: Station, o: int) -> None:
        self.o_left[o] = self.now
        s.wip -= 1
        if self.o_exception[o]:
            self.staff_submit("exception", o)
        else:
            self.o_done[o] = self.now
            self.n_done += 1
        self.dispatch()

    # ============================================================ R4 작업 종료·R5 충전·R9 로봇 고장
    def on_task_end(self, tid, _):
        r, b = self.t_robot[tid], self.t_bin[tid]
        self.t_times[tid][5] = self.now
        self.bin_locked[b] = False
        if r >= 0:
            d = self.d
            self.rx[r], self.ry[r], self.rz[r], self.rrack[r] = d.bin_x[b], d.bin_y[b], d.bin_z[b], True
            self.r_batt[r] -= self.now - self.r_task_start[r]
            if self.r_fault_q[r]:              # 고장 이후 처음으로 작업을 마친 시점
                self.robot_fault(r, self.r_fault_q[r].popleft())
            else:
                self.after_work(r)
        self.try_assign()

    def after_work(self, r: int) -> None:
        if self.r_batt[r] < C.BATTERY_LOW_S:
            self.go_charge(r)
        else:
            self.make_idle(r)

    def make_idle(self, r: int) -> None:
        self.set_robot(r, RB_IDLE)
        self.r_idle[r] = True
        self.n_idle += 1

    def go_charge(self, r: int) -> None:
        tt = np.array([travel(self.rx[r], self.ry[r], self.rz[r], self.rrack[r], cx, 0.0, 0.0, False)
                       for cx in self.ch_x])
        c = int(np.lexsort((np.arange(len(tt)), tt, self.ch_count))[0])
        self.ch_count[c] += 1
        self.set_robot(r, RB_CHARGE)
        self.r_batt[r] -= tt[c]
        self.push(self.now + tt[c], EV_AT_CHARGER, r, c)
        if self.charge_log is not None:
            self.charge_log.append((r, self.ch_slots[c], self.now, self.now + tt[c]))

    def on_at_charger(self, r, c):
        self.rx[r], self.ry[r], self.rz[r], self.rrack[r] = self.ch_x[c], 0.0, 0.0, False
        if self.ch_busy[c]:
            self.ch_queue[c].append(r)
        else:
            self.start_charge(r, c)

    def start_charge(self, r: int, c: int) -> None:
        self.ch_busy[c] = True
        self.ch_since[c] = self.now
        dur = (C.BATTERY_FULL_S - self.r_batt[r]) / C.CHARGE_RATIO
        self.push(self.now + dur, EV_CHARGED, r, c)

    def on_charged(self, r, c):
        self.acc_charger.add(0, self.ch_since[c], self.now)
        self.ch_busy[c] = False
        self.ch_count[c] -= 1
        self.r_batt[r] = C.BATTERY_FULL_S
        if self.r_fault_q[r]:                  # 충전 중 고장 → 충전 후 정지
            self.robot_fault(r, self.r_fault_q[r].popleft())
        else:
            self.make_idle(r)
        if self.ch_queue[c]:
            self.start_charge(self.ch_queue[c].popleft(), c)
        self.try_assign()

    def on_robot_fault(self, r, rec):
        if self.r_idle[r]:                     # 유휴 중이면 즉시
            self.r_idle[r] = False
            self.n_idle -= 1
            self.robot_fault(r, rec)
        else:
            self.r_fault_q[r].append(rec)

    def robot_fault(self, r: int, rec: str) -> None:
        self.r_faulted[r] = True
        self.set_robot(r, RB_FAULT)
        if self.fault_log is not None:
            self.fault_log.append([r, rec, self.now, math.nan])
        if rec == "AUTO":
            self.auto_recoveries.append(("robot_auto", r, self.now))
            self.push(self.now + C.ROBOT_AUTO_S, EV_ROBOT_RESUME, r)
        else:
            self.staff_submit("robot_tech", r)

    def on_robot_resume(self, r, _=None):
        self.r_faulted[r] = False
        if self.fault_log is not None:
            for rec in reversed(self.fault_log):
                if rec[0] == r and math.isnan(rec[3]):
                    rec[3] = self.now
                    break
        if self.r_fault_q[r]:                  # 대기 중 또 다른 고장 이벤트가 발생해 있으면 이어서
            self.robot_fault(r, self.r_fault_q[r].popleft())
            return
        self.after_work(r)
        self.try_assign()

    # ============================================================ R9 인력
    def staff_on_shift(self, t: float) -> int:
        return self.cfg.staff_night if is_night(t) else self.cfg.staff_day

    def staff_submit(self, kind: str, arg) -> None:
        self.staff_requests.append((kind, arg, self.now))   # 인적 개입 건수(발생 기준)
        self.n_ev += 1
        self.staff_q.append([C.STAFF_JOBS[kind][0], self.now, self.n_ev, kind, arg])
        self.staff_try()

    def staff_try(self) -> None:
        while self.staff_q and self.staff_busy < self.staff_on_shift(self.now):
            job = min(self.staff_q)            # (우선순위, 발생 시각, 순번)
            self.staff_q.remove(job)
            _, t0, _, kind, arg = job
            self.staff_busy += 1
            dur = C.STAFF_JOBS[kind][1]
            self.staff_jobs.append((kind, arg, t0, self.now, self.now + dur))
            if kind == "roll_pre":             # 선제 교체: 작업 중 해당 설비 정지
                self.bag_stop(self.st[arg], "roll_pre")
            elif kind == "pad_pre":
                self.arm_stop(self.st[arg], "pad_pre")
            self.push(self.now + dur, EV_STAFF_DONE, kind, arg)

    def on_staff_done(self, kind, arg):
        self.staff_busy -= 1
        if kind == "exception":
            self.o_done[arg] = self.now
            self.n_done += 1
        elif kind == "robot_tech":
            self.on_robot_resume(arg)
        else:
            s = self.st[arg]
            if kind == "arm_tech":
                self.arm_resume(s, "arm_fault")
            elif kind in ("pad", "pad_pre"):
                self.arm_resume(s, kind)
            elif kind == "jam_tech":
                self.bag_resume(s, "jam")
            elif kind in ("roll", "roll_pre"):
                s.roll_left = s.roll_cap
                self.bag_resume(s, kind)
            elif kind == "reload":
                s.has_spare = True
                if "roll" in s.bag_stops:      # 두 롤 모두 비어 멈춰 있었으면 즉시 전환
                    self._stop_end(s, "roll")
                    s.bag_stops.discard("roll")
                    self.splice(s)
        self.staff_try()

    def on_shift(self, _a, _b):
        self.staff_try()

    def on_preempt(self, _a, _b):
        """선제 교체 점검(정책): 롤 잔량·패드 사용량 기준으로 교체 작업 등록."""
        pol = self.cfg.policy
        rf, pf = pol.get("preempt_roll_frac"), pol.get("preempt_pad_frac")
        queued = {(j[3], j[4]) for j in self.staff_q}
        for s in self.st:
            if (rf is not None and not s.bag_stops and s.roll_left < rf * s.roll_cap
                    and ("roll_pre", s.i) not in queued):
                self.staff_submit("roll_pre", s.i)
            if (pf is not None and not s.arm_stops and s.pad_used > pf * C.PAD_LIFE_TRIES
                    and ("pad_pre", s.i) not in queued):
                self.staff_submit("pad_pre", s.i)
