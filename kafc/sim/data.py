"""엔진 입력: 정제 결과(out/clean)를 배열 형태로 바꾼다."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from ..config import OUT_DIR, PACKAGING_TYPES
from ..pipeline import load_clean

BAG_IDX = {"S": 0, "M": 1, "L": 2}
PKG_IDX = {p: i for i, p in enumerate(PACKAGING_TYPES)}


@dataclass
class SimData:
    # 주문 (자동화 대상만, 접수 순)
    order_id: np.ndarray
    order_t: np.ndarray          # 접수 시각 (s)
    order_bag: np.ndarray        # 0=S,1=M,2=L
    order_deadline: np.ndarray   # 마감 (s)
    order_date: np.ndarray       # "11/11"
    order_wave: np.ndarray
    order_line0: np.ndarray      # 라인 배열 시작 인덱스
    order_line1: np.ndarray      # 끝(배타)
    order_items: np.ndarray      # 상품 수 합
    # 주문 라인 (주문별 line_no 순)
    line_sku: np.ndarray         # SKU 인덱스
    line_qty: np.ndarray
    line_pkg: np.ndarray         # 포장형태 인덱스
    # 빈 (bin_id 순)
    bin_id: np.ndarray
    bin_x: np.ndarray
    bin_y: np.ndarray
    bin_z: np.ndarray
    sku_bins: dict               # SKU 인덱스 → 빈 인덱스 배열(bin_id 순)
    sku_ids: np.ndarray

    @property
    def n_orders(self) -> int:
        return len(self.order_id)


@dataclass
class SimEvents:
    """S2 이벤트표. 시각은 시뮬레이션 초."""
    robot: list      # (시각, 로봇 인덱스, 'AUTO'|'TECH')
    arm: list        # (시각, 슬롯, 'AUTO'|'TECH')
    jams: dict       # 슬롯 → [(bag 순번, 'AUTO'|'TECH'), ...] (순번 오름차순)


def load_events(n_robots: int, slots, data_dir=None) -> SimEvents:
    from ..config import DATA_DIR, T0
    from ..loader import read_raw
    data_dir = data_dir or DATA_DIR
    t0 = pd.Timestamp(T0)
    sec = lambda s: (pd.to_datetime(s.str.strip()) - t0).dt.total_seconds()  # noqa: E731

    r = read_raw("robot_faults", data_dir)
    r["k"] = r["robot_id"].str.strip().str[1:].astype(int) - 1
    r = r[(r["k"] >= 0) & (r["k"] < n_robots)].assign(t=lambda x: sec(x["fault_time"]))
    a = read_raw("arm_faults", data_dir)
    a["station_slot"] = a["station_slot"].str.strip().str.upper()
    a = a[a["station_slot"].isin(set(slots))].assign(t=lambda x: sec(x["fault_time"]))
    j = read_raw("bagger_jams", data_dir)
    j["station_slot"] = j["station_slot"].str.strip().str.upper()
    j["n"] = j["bag_seq_no"].astype(int)
    j = j[j["station_slot"].isin(set(slots))].sort_values(["station_slot", "n"])
    rec = lambda s: s.str.strip().str.upper()  # noqa: E731
    return SimEvents(
        robot=list(zip(r["t"], r["k"], rec(r["recovery_type"]))),
        arm=list(zip(a["t"], a["station_slot"], rec(a["recovery_type"]))),
        jams={s: list(zip(g["n"], rec(g["recovery_type"]))) for s, g in j.groupby("station_slot")},
    )


def build(g35: bool = False, out_dir=OUT_DIR) -> SimData:
    sfx = "_g35" if g35 else ""
    orders = load_clean("orders_judged" + sfx, out_dir)
    orders = orders[orders["automatable"]].sort_values(["t_s", "order_id"]).reset_index(drop=True)
    lines = load_clean("order_lines_clean" + sfx, out_dir)
    sku = load_clean("sku_clean", out_dir)
    bins = load_clean("bins_clean", out_dir).sort_values("bin_id").reset_index(drop=True)

    sku_ids = sku["sku_id"].to_numpy()
    sku_idx = {s: i for i, s in enumerate(sku_ids)}
    pkg_of = dict(zip(sku["sku_id"], sku["packaging_type"]))

    oidx = pd.Series(np.arange(len(orders)), index=orders["order_id"])
    lines = lines[lines["order_id"].isin(oidx.index)].copy()
    lines["oi"] = lines["order_id"].map(oidx)
    lines = lines.sort_values(["oi", "line_no"]).reset_index(drop=True)
    counts = np.bincount(lines["oi"].to_numpy(), minlength=len(orders))
    line1 = np.cumsum(counts)
    line0 = line1 - counts
    items = np.bincount(lines["oi"].to_numpy(), weights=lines["qty"].to_numpy(), minlength=len(orders))

    sku_bins: dict[int, np.ndarray] = {}
    b_sku = bins["sku_id"].map(sku_idx).to_numpy()
    order_b = np.argsort(b_sku, kind="stable")
    sorted_sku = b_sku[order_b]
    starts = np.flatnonzero(np.r_[True, sorted_sku[1:] != sorted_sku[:-1]])
    ends = np.r_[starts[1:], len(sorted_sku)]
    for s, e in zip(starts, ends):
        sku_bins[int(sorted_sku[s])] = order_b[s:e]   # bin_id 순 유지(stable)

    return SimData(
        order_id=orders["order_id"].to_numpy(),
        order_t=orders["t_s"].to_numpy(dtype=float),
        order_bag=orders["bag"].map(BAG_IDX).to_numpy(),
        order_deadline=orders["deadline_s"].to_numpy(dtype=float),
        order_date=orders["order_date"].to_numpy(),
        order_wave=orders["wave"].to_numpy(),
        order_line0=line0, order_line1=line1, order_items=items.astype(int),
        line_sku=lines["sku_id"].map(sku_idx).to_numpy(),
        line_qty=lines["qty"].to_numpy(),
        line_pkg=lines["sku_id"].map(pkg_of).map(PKG_IDX).to_numpy(),
        bin_id=bins["bin_id"].to_numpy(),
        bin_x=bins["x_m"].to_numpy(dtype=float), bin_y=bins["y_m"].to_numpy(dtype=float),
        bin_z=bins["z_m"].to_numpy(dtype=float),
        sku_bins=sku_bins, sku_ids=sku_ids,
    )


def subset(data: SimData, growth: float | None = None, divert: dict | None = None, out_dir=OUT_DIR) -> tuple[SimData, dict]:
    """물량 단계·피크 분산 (로드맵 검토용, 표준 규칙 밖의 what-if).

    growth: G35 데이터에서 복제 주문(-G)을 growth/0.35 비율만 남긴다 (0.10 → 기준 물량 +10%).
            주문 ID 해시로 고르므로 같은 값이면 항상 같은 주문.
    divert: {"dates": ["11/11"], "pct": 15, "services": ["일반"]} — 해당 일자·서비스 주문의 pct%를
            외부 3PL로 이관(센터에서 처리하지 않음). 이관 건수는 info로 돌려준다.
    """
    import zlib
    ids = data.order_id.astype(str)
    h = np.array([zlib.crc32(s.encode()) % 10000 for s in ids])
    keep = np.ones(len(ids), bool)
    info = {"orders_before": int(len(ids))}
    if growth is not None:
        rep = np.char.endswith(ids, "-G")
        keep &= ~rep | (h < round(float(growth) / 0.35 * 10000))
    if divert:
        svc = load_clean("orders_judged" + ("_g35" if np.char.endswith(ids, "-G").any() else ""), out_dir)
        svc = dict(zip(svc["order_id"].astype(str), svc["service_type"]))
        s = np.array([svc.get(x, "") for x in ids])
        h2 = np.array([zlib.crc32((x + "#d").encode()) % 10000 for x in ids])
        m = keep & np.isin(data.order_date, divert.get("dates", [])) & np.isin(s, divert.get("services", ["일반"])) \
            & (h2 < float(divert.get("pct", 0)) * 100)
        info["diverted"] = int(m.sum())
        info["diverted_by_date"] = {d: int((m & (data.order_date == d)).sum()) for d in divert.get("dates", [])}
        keep &= ~m
    info["orders_after"] = int(keep.sum())
    idx = np.flatnonzero(keep)
    pick = lambda a: a[idx]  # noqa: E731
    return replace(data, order_id=pick(data.order_id), order_t=pick(data.order_t), order_bag=pick(data.order_bag),
                   order_deadline=pick(data.order_deadline), order_date=pick(data.order_date),
                   order_wave=pick(data.order_wave), order_line0=pick(data.order_line0),
                   order_line1=pick(data.order_line1), order_items=pick(data.order_items)), info
