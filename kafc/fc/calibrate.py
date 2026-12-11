"""빠른 모델(보관·포장) ↔ 정밀 엔진 비교 검증.

정밀 엔진의 S1(PoC 성능, 고장·잼·소모품 없음) 실행과 같은 보관·포장 구성으로 빠른 모델을 돌려
11/11 bag 정시율(웨이브 마감 기준)·최종 bag 완료 시각·피크 처리량을 비교한다.
python -m kafc.fc.calibrate
"""
from __future__ import annotations

import json
import sys

import pandas as pd

from ..config import ROOT
from .catalog import ZoneCfg, legacy_center as default_center
from .model import simulate, ts

RUNS = ROOT / "out" / "runs"
PAIRS = [("B0 (기준안)", "B0_S1"), ("최종안", "CAL_FINAL_S1")]


def fast_cfg_from(run: str):
    c = json.loads((RUNS / run / "config.json").read_text(encoding="utf-8"))
    cfg = default_center()
    cfg.name = f"보정-{run}"
    slots = sorted(c["stations"], key=lambda s: int(s[1:]))
    cfg.station_bags = "".join(c["stations"][s] for s in slots)
    cfg.zones["storage"] = ZoneCfg("cube", int(c["n_robots"]) + int(c.get("rented_robots", 0)))
    cfg.zones["packing"] = ZoneCfg("arm", len(slots))
    cfg.chargers, cfg.wip, cfg.gripper = len(c["chargers"]), int(c["wip"]), bool(c["gripper"])
    cfg.inbound_factor = 0.0          # 정밀 엔진에는 입고 적치 작업이 없음
    cfg.start, cfg.end = "11/09 00:00", "11/13 00:00"
    return cfg


def compare() -> pd.DataFrame:
    rows = []
    for label, run in PAIRS:
        k = json.loads((RUNS / run / "kpi.json").read_text(encoding="utf-8"))
        sim, r = simulate(fast_cfg_from(run))
        snaps = r["snaps"]
        d = k["days"]["11/11"]
        rows.append({"구성": label, "정밀 실행": run,
                     "11/11 bag 정시율 — 정밀": d["on_time_pct"], "빠른 모델": r["pack_on_time_pct"],
                     "11/11 최종 bag — 정밀": d["last_done"], "최종 bag — 빠른": r["last_bag"],
                     "피크 실효 UPH — 정밀": k["peak_window_1111"]["station_effective_uph"],
                     "피크 실효 UPH — 빠른": round(sum(s.units for s in sim.st) and _peak_uph(sim), 1)})
    return pd.DataFrame(rows)


def _peak_uph(sim) -> float:
    """11/11 12~16시 상품 처리량 ÷ (4h × 스테이션 수) — 스냅샷 대신 처리 로그가 없으므로 bag 완료 주문의 상품 수로 근사."""
    d = sim.d
    t0, t1 = ts("11/11 12:00"), ts("11/11 16:00")
    units = sum(int(d["o_units"][i]) for i, t in sim.bag_done.items() if t0 <= t < t1 and d["o_auto"][i])
    return units / 4 / len(sim.st)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    df = compare()
    out = ROOT / "out" / "fc"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "calibration.csv", index=False, encoding="utf-8-sig")
    print(df.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
