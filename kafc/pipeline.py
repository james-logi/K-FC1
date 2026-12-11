"""정제 → 판정 → 검증 → 저장을 한 번에 실행하는 파이프라인 (F1 백엔드).

산출물(out/clean/, 모두 UTF-8 BOM CSV — 엑셀에서 바로 열림):
  sku_clean.csv           정제된 SKU 마스터 (d1≥d2≥d3 정렬, 단위 보정, master_ok)
  bins_clean.csv          사용 가능한 빈 + 좌표
  order_lines_clean.csv   유효 주문 라인 (취소·중복·수량0 제외)
  orders_judged.csv       주문 단위 판정 (bag, 불가 사유, 웨이브, 마감)
  poc_clean.csv           PoC 시도 기록 + 사용 플래그
  poc_estimates.csv       포장형태별 1회 성공확률·비전/파지 시간 (S1 입력)
  defect_report.csv       결함 유형·건수·처리 규칙 (답안 1-6)
  verify_travel.csv / verify_bag.csv   검증 파일 대조 결과 (답안 2-1, 2-2)
  summary.json            답안 1-1~1-5, 2-1, 2-2용 집계와 사용한 정책
G35 모드(--g35)는 order_lines_clean_g35.csv / orders_judged_g35.csv 를 추가로 만든다.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .clean import (check_locations, clean_bins, clean_orders, clean_poc, clean_sku, estimate_poc,
                    expand_g35)
from .config import DATA_DIR, OUT_DIR, CleanPolicy
from .defects import DefectLog
from .loader import load_all
from .rules import judge_orders
from .verify import verify_bag, verify_travel


@dataclass
class CleanResult:
    policy: CleanPolicy
    log: DefectLog
    sku: pd.DataFrame
    bins: pd.DataFrame
    locations: pd.DataFrame
    lines: pd.DataFrame
    orders: pd.DataFrame
    poc: pd.DataFrame
    poc_est: pd.DataFrame
    v_travel: pd.DataFrame
    v_bag: pd.DataFrame
    info: dict
    lines_g35: pd.DataFrame | None = None
    orders_g35: pd.DataFrame | None = None
    summary: dict = field(default_factory=dict)


def _pct(x: float) -> float:
    return round(float(x) * 100, 1)


def summarize(res: CleanResult) -> dict:
    o = res.orders
    n = len(o)
    A = o[o["automatable"]]
    reasons = o.loc[~o["automatable"], "na_reason"].value_counts()
    d11 = A[A["order_date"] == "11/11"]
    by_day = A.groupby("order_date").agg(orders=("order_id", "size"), units=("units", "sum"))
    return {
        "1-1_valid_orders": n,
        "1-2_automatable_pct": _pct(A.shape[0] / n),
        "1-3_na_reasons_pct_of_valid": {k: _pct(v / n) for k, v in reasons.items()},
        "1-4_bag_mix_pct": {b: _pct((A["bag"] == b).mean()) for b in ["S", "M", "L"]},
        "1-5_1111_automatable_orders_units": [int(len(d11)), int(d11["units"].sum())],
        "1-6_defect_types": res.log.n_types,
        "2-1_travel_match": f"{int(res.v_travel['match'].sum())}/{len(res.v_travel)}",
        "2-2_bag_match": f"{int(res.v_bag['match'].sum())}/{len(res.v_bag)}",
        "daily_automatable": {d: {"orders": int(r.orders), "units": int(r.units)}
                              for d, r in by_day.iterrows()},
        "wave_1111_orders": d11["wave"].value_counts().sort_index().to_dict(),
        "processing": res.info,
        "policy": res.policy.as_dict(),
    }


def run(policy: CleanPolicy | None = None, data_dir: Path = DATA_DIR, g35: bool = False,
        verbose: bool = True) -> CleanResult:
    policy = policy or CleanPolicy()
    log = DefectLog()
    t = time.perf_counter()
    say = (lambda m: print(f"[{time.perf_counter() - t:6.1f}s] {m}")) if verbose else (lambda m: None)

    raw = load_all(data_dir)
    say("원천 데이터 적재")
    sku = clean_sku(raw["sku"], policy, log)
    sku_ids = set(sku["sku_id"])
    locations = check_locations(raw["locations"], log)
    bins = clean_bins(raw["bins"], locations, sku_ids, policy, log)
    say(f"SKU {len(sku):,} / 빈 {len(bins):,}")

    lines, info = clean_orders(raw["orders"], sku_ids, policy, log)
    usable = set(bins["sku_id"])
    no_bin = set(lines["sku_id"]) & (sku_ids - usable)
    log.add("bins", "주문은 있으나 사용 가능한 빈이 없는 SKU", len(no_bin),
            "해당 SKU를 포함한 주문은 자동화 불가(가용빈없음)" if policy.require_usable_bin
            else "판정에 반영하지 않음", sorted(no_bin))
    say(f"주문 라인 {len(lines):,} / 주문 {info['valid_orders']:,}")

    orders = judge_orders(lines, sku, usable, policy)
    say("R2 판정 완료")

    poc = clean_poc(raw["poc"], sku, policy, log)
    poc_est = estimate_poc(poc)

    v_travel = verify_travel(raw["check_travel"], locations)
    v_bag = verify_bag(raw["check_bag"], orders)
    say(f"검증: 이동시간 {int(v_travel['match'].sum())}/{len(v_travel)}, "
        f"bag {int(v_bag['match'].sum())}/{len(v_bag)}")

    res = CleanResult(policy, log, sku, bins, locations, lines, orders, poc, poc_est,
                      v_travel, v_bag, info)
    if g35:
        res.lines_g35 = expand_g35(lines, raw["g35"], log)
        res.orders_g35 = judge_orders(res.lines_g35, sku, usable, policy)
        say(f"G35 주문 {len(res.orders_g35):,}")
    res.summary = summarize(res)
    return res


def load_clean(name: str, out_dir: Path = OUT_DIR) -> pd.DataFrame:
    """저장된 정제 결과를 다시 읽는다(엔진용). bag='NA'가 결측으로 바뀌지 않도록 읽는다.

    name 예: "orders_judged", "order_lines_clean", "bins_clean", "sku_clean", "poc_estimates"
    """
    df = pd.read_csv(out_dir / f"{name}.csv", encoding="utf-8-sig", keep_default_na=False,
                     na_values=[""], low_memory=False)
    for c in ("dt", "deadline", "updated_at"):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], format="ISO8601")
    for c in ("na_reason", "bag"):
        if c in df.columns:
            df[c] = df[c].fillna("")
    return df


def save(res: CleanResult, out_dir: Path = OUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)

    def w(df: pd.DataFrame, name: str) -> None:
        df.to_csv(out_dir / name, index=False, encoding="utf-8-sig", float_format="%.4f",
                  date_format="%Y-%m-%d %H:%M:%S")

    w(res.sku, "sku_clean.csv")
    w(res.bins, "bins_clean.csv")
    w(res.lines, "order_lines_clean.csv")
    w(res.orders, "orders_judged.csv")
    w(res.poc, "poc_clean.csv")
    w(res.poc_est, "poc_estimates.csv")
    w(res.log.to_frame(), "defect_report.csv")
    w(res.v_travel, "verify_travel.csv")
    w(res.v_bag, "verify_bag.csv")
    if res.orders_g35 is not None:
        w(res.lines_g35, "order_lines_clean_g35.csv")
        w(res.orders_g35, "orders_judged_g35.csv")
    (out_dir / "summary.json").write_text(
        json.dumps(res.summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return out_dir
