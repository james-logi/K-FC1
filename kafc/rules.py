"""표준 규칙 R1(웨이브·마감), R2(자동화 적합성·bag), R3(이동시간)."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from .config import (BAGS, FLOOR_A, FLOOR_V, ITEM_MAX_D1_MM, ITEM_MAX_WEIGHT_G, LIFT_A, LIFT_V,
                     MOUNT_S, NA_REASONS, ORDER_MAX_WEIGHT_G, T0, TURN_S, WAVES, CleanPolicy)

_T0 = pd.Timestamp(T0)


# =========================================================================== R3
class Point(NamedTuple):
    x: float
    y: float
    z: float
    in_rack: bool  # 랙 로케이션이면 True (승강·마운트 시간 발생)


def station_point(slot: str | int) -> Point:
    p = int(str(slot).lstrip("Pp"))
    return Point(1.2 + (p - 1) * 2.4, 0.0, 0.0, False)


def charger_point(slot: str | int) -> Point:
    c = int(str(slot).lstrip("Cc"))
    return Point(0.8 + (c - 1) * 1.6, 0.0, 0.0, False)


def location_point(aisle: int, column: int, level: int) -> Point:
    return Point(1.2 + (aisle - 1) * 2.4, 6.0 + (column - 1) * 0.7, 0.35 + (level - 1) * 0.5, True)


def leg(d, v: float, a: float):
    """구간 시간 leg(d; v, a). 스칼라·배열 모두 지원."""
    d = np.asarray(d, dtype=float)
    out = np.where(d < v * v / a, 2.0 * np.sqrt(np.maximum(d, 0) / a), d / v + v / a)
    out = np.where(d <= 1e-9, 0.0, out)
    return out if out.ndim else float(out)


def travel_time_vec(x1, y1, z1, r1, x2, y2, z2, r2):
    """이동시간(반출·반입 제외) — 인자는 브로드캐스트 가능한 배열. 엔진의 빈·로봇 선택용."""
    x1, y1, z1, x2, y2, z2 = (np.asarray(v, dtype=float) for v in (x1, y1, z1, x2, y2, z2))
    r1, r2 = np.asarray(r1, dtype=bool), np.asarray(r2, dtype=bool)
    dx = np.abs(x1 - x2)
    same_aisle = (y1 > 0) & (y2 > 0) & (dx < 1e-9)
    # 같은 통로: |y1-y2| 한 구간 / 그 밖: y1, |dx|, y2 세 구간
    s1 = np.where(same_aisle, np.abs(y1 - y2), y1)
    s2 = np.where(same_aisle, 0.0, dx)
    s3 = np.where(same_aisle, 0.0, y2)
    n = (s1 > 1e-9).astype(int) + (s2 > 1e-9) + (s3 > 1e-9)
    floor = (leg(s1, FLOOR_V, FLOOR_A) + leg(s2, FLOOR_V, FLOOR_A) + leg(s3, FLOOR_V, FLOOR_A)
             + TURN_S * np.maximum(n - 1, 0))
    lift = (np.where(r1, leg(z1, LIFT_V, LIFT_A) + MOUNT_S, 0.0)
            + np.where(r2, leg(z2, LIFT_V, LIFT_A) + MOUNT_S, 0.0))
    return floor + lift


def travel_time(a: Point, b: Point) -> float:
    return float(travel_time_vec(a.x, a.y, a.z, a.in_rack, b.x, b.y, b.z, b.in_rack))


# =========================================================================== R1
def assign_wave(dt: pd.Series) -> pd.DataFrame:
    """접수 시각 → 웨이브, bag 완료 마감 시각, 마감(시뮬레이션 초)."""
    h = dt.dt.hour
    day = dt.dt.normalize()
    wave = pd.Series("", index=dt.index)
    dl_h = pd.Series(np.nan, index=dt.index)
    for name, h1, h2, deadline_h in WAVES:
        m = (h >= h1) & (h < h2)
        wave[m] = name
        dl_h[m] = deadline_h
    deadline = day + pd.to_timedelta(dl_h, unit="h")
    return pd.DataFrame({
        "order_date": day.dt.strftime("%m/%d"),
        "wave": wave,
        "deadline": deadline,
        "deadline_s": (deadline - _T0).dt.total_seconds().astype(int),
    })


# =========================================================================== R2
def judge_orders(lines: pd.DataFrame, sku: pd.DataFrame, usable_skus: set | None,
                 policy: CleanPolicy) -> pd.DataFrame:
    """주문 단위 자동화 적합성과 필요 bag 크기(S/M/L/NA) 판정.

    lines: clean_orders 결과 / sku: clean_sku 결과 / usable_skus: 재고 있는 빈이 있는 SKU 집합
    한 주문에 불가 사유가 여럿이면 config.NA_REASONS 순서상 앞의 사유로 기록한다.
    """
    L_bag = BAGS[-1]
    s = sku.set_index("sku_id")
    x = lines.join(s[["packaging_type", "d1", "d2", "d3", "weight_g", "fragile", "master_ok"]],
                   on="sku_id")
    in_master = x["master_ok"].notna()
    ok_master = x["master_ok"].eq(True)

    code = np.full(len(x), 99)
    conds = [
        ~in_master,                                                        # SKU미등록
        in_master & ~ok_master,                                            # 마스터결측
        (~x["sku_id"].isin(usable_skus) if (policy.require_usable_bin and usable_skus is not None)
         else pd.Series(False, index=x.index)),                            # 가용빈없음
        x["fragile"] != "N",                                               # 파손주의
        x["weight_g"] > ITEM_MAX_WEIGHT_G,                                 # 상품중량>3kg
        x["d1"] > ITEM_MAX_D1_MM,                                          # 최장변>450mm
        (x["d1"] > L_bag[1]) | (x["d2"] > L_bag[2]) | (x["d3"] > L_bag[3]),  # 상품 L bag 초과
    ]
    for i in range(len(conds) - 1, -1, -1):  # 뒤에서부터 덮어써서 앞 사유가 우선
        code = np.where(conds[i].to_numpy() & (in_master | (i == 0)).to_numpy(), i, code)
    x["code"] = code
    x["w_line"] = x["weight_g"] * x["qty"]
    x["d3_line"] = x["d3"] * x["qty"]

    g = x.groupby("order_id", sort=False)
    R = g.agg(dt=("dt", "first"), t_s=("t_s", "first"), service_type=("service_type", "first"),
              n_lines=("line_no", "size"), units=("qty", "sum"), weight_g=("w_line", "sum"),
              max_d1=("d1", "max"), max_d2=("d2", "max"), sum_d3=("d3_line", "sum"),
              code=("code", "min"))

    item_ok = R["code"] == 99
    over_w = item_ok & (R["weight_g"] > ORDER_MAX_WEIGHT_G)
    R.loc[over_w, "code"] = 7
    bag = pd.Series("NA", index=R.index)
    rest = item_ok & ~over_w
    for name, a1, a2, a3, _ in reversed(BAGS):  # 큰 bag부터 덮어써 가장 작은 bag이 남게
        fit = rest & (R["max_d1"] <= a1) & (R["max_d2"] <= a2) & (R["sum_d3"] <= a3)
        bag[fit] = name
    R.loc[rest & (bag == "NA"), "code"] = 8
    R["bag"] = bag
    R["na_reason"] = [NA_REASONS[c] if c < 99 else "" for c in R["code"]]
    R["automatable"] = R["bag"] != "NA"
    R = R.drop(columns="code").reset_index()
    R = pd.concat([R, assign_wave(R["dt"])], axis=1)
    return R.sort_values(["t_s", "order_id"]).reset_index(drop=True)
