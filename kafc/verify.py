"""검증 파일 대조 — 답안 2-1(이동시간 40건), 2-2(bag 판정 32건)."""
from __future__ import annotations

import pandas as pd

from .rules import Point, charger_point, location_point, station_point, travel_time


def _point(kind: str, ident: str, loc_index: pd.DataFrame) -> Point:
    kind = kind.strip().upper()
    if kind == "STATION":
        return station_point(ident)
    if kind == "CHARGER":
        return charger_point(ident)
    r = loc_index.loc[ident.strip()]
    return location_point(int(r["aisle"]), int(r["column"]), int(r["level"]))


def verify_travel(check: pd.DataFrame, locations: pd.DataFrame, tol: float = 0.1) -> pd.DataFrame:
    idx = locations.set_index("location_id")
    rows = []
    for _, c in check.iterrows():
        t = travel_time(_point(c["from_type"], c["from_id"], idx), _point(c["to_type"], c["to_id"], idx))
        exp = float(c["expected_move_sec"])
        rows.append({**c.to_dict(), "computed_sec": round(t, 2), "diff": round(t - exp, 3),
                     "match": abs(t - exp) <= tol})
    return pd.DataFrame(rows)


def verify_bag(check: pd.DataFrame, judged: pd.DataFrame) -> pd.DataFrame:
    j = check.merge(judged[["order_id", "bag", "na_reason"]], on="order_id", how="left")
    j["bag"] = j["bag"].fillna("(정제 후 없음)")
    j["match"] = j["expected_bag"].str.strip() == j["bag"]
    return j
