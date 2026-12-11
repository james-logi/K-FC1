"""CLI: python -m kafc.sim [--scenario S0|S1] [--name B0_S0] [--wip 6] [--robots 180] ...

사전 조건: python -m kafc 로 out/clean/ 정제 결과가 있어야 한다.
결과: out/runs/<name>/ (kpi.json, daily.csv, hourly.csv, orders_result.csv, stations.csv, *.parquet)
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from .config import SimConfig
from .data import build
from .engine import Simulator
from .stats import save_run


def parse_stations(text: str) -> dict:
    return {kv.split(":")[0].strip().upper(): kv.split(":")[1].strip().upper() for kv in text.split(",")}


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="kafc.sim", description="K-AFC 1주 시뮬레이션")
    ap.add_argument("--config", help="SimConfig JSON 파일(지정하면 아래 옵션보다 우선)")
    ap.add_argument("--scenario", default="S0", choices=["S0", "S1", "S2", "G35"])
    ap.add_argument("--splicer", action="store_true", help="자동 롤 스플라이서 옵션")
    ap.add_argument("--preempt", help='선제 교체 정책 "시각:롤잔량비율:패드사용비율" 예: "19:0.5:0.5"')
    ap.add_argument("--name")
    ap.add_argument("--stations", help='예: "P02:S,P04:M,..." (기본 B0)')
    ap.add_argument("--robots", type=int)
    ap.add_argument("--chargers", help='예: "C01,C03,..." (기본 B0)')
    ap.add_argument("--wip", type=int)
    ap.add_argument("--staff-day", type=int)
    ap.add_argument("--staff-night", type=int)
    ap.add_argument("--gripper", action="store_true")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--no-log", action="store_true", help="애니메이션 로그 저장 생략")
    a = ap.parse_args(argv)

    if a.config:
        cfg = SimConfig.from_json(a.config)
    else:
        cfg = SimConfig(scenario=a.scenario)
        if a.stations:
            cfg.stations = parse_stations(a.stations)
        if a.chargers:
            cfg.chargers = [c.strip().upper() for c in a.chargers.split(",")]
        for k in ["robots", "wip", "staff_day", "staff_night", "seed"]:
            v = getattr(a, k)
            if v is not None:
                setattr(cfg, "n_robots" if k == "robots" else k, v)
        cfg.gripper = a.gripper
        cfg.splicer = a.splicer
        cfg.g35 = cfg.scenario == "G35"
        if a.preempt:
            hrs, rf, pf = a.preempt.split(":")
            cfg.policy.update(preempt_hours=[int(h) for h in hrs.split("/")],
                              preempt_roll_frac=float(rf), preempt_pad_frac=float(pf))
        cfg.record_log = not a.no_log
        cfg.name = a.name or f"B0_{cfg.scenario}"

    t0 = time.perf_counter()
    data = build(g35=cfg.g35)
    print(f"[{time.perf_counter() - t0:6.1f}s] 입력 주문 {data.n_orders:,} / 빈 {len(data.bin_id):,}")
    sim = Simulator(cfg, data)
    sim.run(progress=lambda t, n, tot: print(
        f"[{time.perf_counter() - t0:6.1f}s] 시뮬레이션 {t / 86400:4.1f}일 경과, 완료 {n:,}/{tot:,}"))
    elapsed = time.perf_counter() - t0
    out, s = save_run(sim, elapsed)
    print(f"[{time.perf_counter() - t0:6.1f}s] 저장: {out}")
    print(json.dumps({k: s[k] for k in ["on_time_pct_week", "late_orders", "exceptions",
                                        "last_order_done", "days", "peak_window_1111", "capex",
                                        "s2", "events"]}, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
