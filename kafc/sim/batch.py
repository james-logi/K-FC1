"""대안 배치 실행·비교 (F6 백엔드).

python -m kafc.sim.batch alternatives/round1.json [--workers 4]

JSON 형식:
{
  "batch": "round1",
  "base": {"scenario": "S2"},                       # 모든 대안 공통 (SimConfig 필드)
  "alternatives": [
    {"name": "A0_B0", "desc": "벤더 기준안"},
    {"name": "A3_splicer", "desc": "스플라이서", "splicer": true},
    ...
  ]
}
결과: out/runs/<name>/ (대안별) + out/compare/<batch>.csv / .json (비교표)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from ..config import ROOT
from .config import SimConfig

COMPARE_DIR = ROOT / "out" / "compare"
_DATA_CACHE: dict = {}


def _bag_mix(stations: dict) -> str:
    return "/".join(str(sum(1 for b in stations.values() if b == k)) for k in "SML")


def run_one(cfg_dict: dict) -> dict:
    """작업 프로세스: 1개 대안 실행 → 비교표 1행."""
    from .data import build
    from .engine import Simulator
    from .stats import save_run

    desc = cfg_dict.pop("desc", "")
    cfg = SimConfig(**cfg_dict)
    cfg.g35 = cfg.scenario == "G35"
    t0 = time.perf_counter()
    if cfg.g35 not in _DATA_CACHE:
        _DATA_CACHE[cfg.g35] = build(g35=cfg.g35)
    data, info = _DATA_CACHE[cfg.g35], None
    if cfg.policy.get("growth") is not None or cfg.policy.get("divert"):
        from .data import subset
        data, info = subset(data, cfg.policy.get("growth"), cfg.policy.get("divert"))
    sim = Simulator(cfg, data).run()
    _, s = save_run(sim, time.perf_counter() - t0)
    row = row_from_summary(cfg, desc, s)
    if info:
        row.update({"growth": cfg.policy.get("growth"), "orders": info["orders_after"], "diverted": info.get("diverted", 0),
                    "diverted_1111": info.get("diverted_by_date", {}).get("11/11", 0)})
    return row


def row_from_summary(cfg: SimConfig, desc: str, s: dict) -> dict:
    d = s["days"]
    g = lambda day, k="on_time_pct": d.get(day, {}).get(k)  # noqa: E731
    s2 = s.get("s2", {})
    ns = s2.get("4-3_night_stop_station_hours", {})
    pol = cfg.policy
    return {
        "name": cfg.name, "desc": desc, "scenario": cfg.scenario,
        "stations": len(cfg.stations), "bag_S/M/L": _bag_mix(cfg.stations),
        "slots": ",".join(f"{k}:{v}" for k, v in sorted(cfg.stations.items(), key=lambda x: int(x[0][1:]))),
        "robots": cfg.n_robots, "rented": cfg.rented_robots, "chargers": len(cfg.chargers), "wip": cfg.wip,
        "staff_day": cfg.staff_day, "staff_night": cfg.staff_night,
        "splicer": cfg.splicer, "gripper": cfg.gripper,
        "preempt": (f"{pol.get('preempt_hours')} roll<{pol.get('preempt_roll_frac')} pad>{pol.get('preempt_pad_frac')}"
                    if pol.get("preempt_hours") else ""),
        "capex": s["capex"]["capex"], "within_470": s["capex"]["within_phase1_limit"],
        "opex": s.get("opex", {}).get("opex"),
        "on_time_week": s["on_time_pct_week"],
        "on_time_1110": g("11/10"), "on_time_1111": g("11/11"), "W4_1111": g("11/11", "W4_on_time_pct"),
        "on_time_1112": g("11/12"), "last_done_1111": g("11/11", "last_done"),
        "late_orders": s["late_orders"],
        "exceptions_per_day": s2.get("4-4_exceptions_per_day"),
        "interventions_per_day": s2.get("4-4_interventions_per_day"),
        "night_interventions_per_day": s2.get("night_interventions_per_day"),
        "night_stop_roll": ns.get("롤"), "night_stop_jam": ns.get("잼"),
        "night_stop_arm": ns.get("로봇팔고장"), "night_stop_pad": ns.get("패드"),
        "peak_uph": s["peak_window_1111"]["station_effective_uph"],
        "peak_arm_supply_wait": s["peak_window_1111"]["arm_pct"]["공급대기"],
        "last_order_done": s["last_order_done"], "elapsed_s": s["elapsed_s"],
    }


def run_batch(spec: dict, workers: int = 4, log=print) -> pd.DataFrame:
    base = spec.get("base", {})
    cfgs = []
    for alt in spec["alternatives"]:
        c = {**base, **alt}
        c.setdefault("record_log", False)
        c["policy"] = {**base.get("policy", {}), **alt.get("policy", {})}
        cfgs.append(c)
    rows = []
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run_one, dict(c)): c["name"] for c in cfgs}
        for f in as_completed(futs):
            r = f.result()
            rows.append(r)
            log(f"[{time.perf_counter() - t0:6.0f}s] {r['name']:24s} 주간 {r['on_time_week']:5.1f}%  "
                f"11/11 {r['on_time_1111']}% (W4 {r['W4_1111']}%)  CAPEX {r['capex']}  OPEX {r['opex']}")
    order = {c["name"]: i for i, c in enumerate(cfgs)}
    df = pd.DataFrame(rows).sort_values("name", key=lambda s: s.map(order)).reset_index(drop=True)
    COMPARE_DIR.mkdir(parents=True, exist_ok=True)
    name = spec.get("batch", "batch")
    df.to_csv(COMPARE_DIR / f"{name}.csv", index=False, encoding="utf-8-sig")
    (COMPARE_DIR / f"{name}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return df


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="kafc.sim.batch")
    ap.add_argument("spec", type=Path)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args(argv)
    spec = json.loads(a.spec.read_text(encoding="utf-8"))
    df = run_batch(spec, a.workers)
    cols = ["name", "capex", "opex", "on_time_week", "on_time_1110", "on_time_1111", "W4_1111",
            "on_time_1112", "night_interventions_per_day", "night_stop_roll", "night_stop_jam", "peak_uph"]
    print(df[cols].to_string(index=False))
    print(f"저장: {COMPARE_DIR / (spec.get('batch', 'batch') + '.csv')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
