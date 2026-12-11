"""CLI: python -m kafc [--g35] [--out DIR] [--zero-qty drop_line|drop_order] ...

정제·판정을 실행하고 out/clean/ 에 결과를 저장한 뒤 결함 보고서와 핵심 집계를 출력한다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from .config import DATA_DIR, OUT_DIR, CleanPolicy
from .pipeline import run, save


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="kafc", description="K-AFC 데이터 정제·판정")
    ap.add_argument("--data", type=Path, default=DATA_DIR)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--g35", action="store_true", help="G35 복제 주문까지 생성·판정")
    ap.add_argument("--zero-qty", choices=["drop_line", "drop_order"], default="drop_line")
    ap.add_argument("--fragile-blank", choices=["Y", "N"], default="Y")
    ap.add_argument("--no-bin-check", action="store_true", help="가용 빈 없는 SKU를 판정에 반영하지 않음")
    ap.add_argument("--keep-poc-anomaly", action="store_true", help="10/14 오전 이상 구간을 제외하지 않음")
    a = ap.parse_args(argv)

    pol = CleanPolicy(zero_qty=a.zero_qty, fragile_blank_as=a.fragile_blank,
                      require_usable_bin=not a.no_bin_check)
    if a.keep_poc_anomaly:
        pol.poc_exclude_windows = []

    res = run(pol, a.data, g35=a.g35)
    out = save(res, a.out)

    pd.set_option("display.width", 200, "display.max_colwidth", 60)
    print("\n== 결함 보고서 ==")
    print(res.log.to_frame()[["no", "kind", "table", "defect", "count", "rule"]].to_string(index=False))
    s = res.summary
    print("\n== 핵심 집계 ==")
    for k in ["1-1_valid_orders", "1-2_automatable_pct", "1-3_na_reasons_pct_of_valid",
              "1-4_bag_mix_pct", "1-5_1111_automatable_orders_units", "1-6_defect_types",
              "2-1_travel_match", "2-2_bag_match"]:
        print(f"{k:38s} {s[k]}")
    print("\n== PoC 추정 (S1 입력) ==")
    cols = ["packaging_type", "trials", "p_success", "p_item_3tries", "vision_mean_s", "grasp_mean_s"]
    print(res.poc_est[cols].round(3).to_string(index=False))
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
