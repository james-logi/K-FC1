"""KPI 집계(부록 A R10)와 실행 결과 저장."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import ROOT, T0
from .config import STAFF_JOBS, capex, opex
from .engine import ARM_STATES, ROBOT_STATES, STOP_CAUSE, Simulator, is_night

RUNS_DIR = ROOT / "out" / "runs"
_T0 = pd.Timestamp(T0)
PEAK_WINDOW = (2 * 24 + 12, 2 * 24 + 16)   # 11/11 12:00~16:00 (시간 인덱스)


def _fmt(t: float) -> str:
    return "" if np.isnan(t) else (_T0 + pd.Timedelta(seconds=float(t))).strftime("%m/%d %H:%M")


def _pct(x) -> float:
    return round(float(x) * 100, 1)


def order_results(sim: Simulator) -> pd.DataFrame:
    d = sim.d
    slots = np.array([s.slot for s in sim.st] + [""])
    df = pd.DataFrame({
        "order_id": d.order_id, "order_date": d.order_date, "wave": d.order_wave,
        "bag": np.array(["S", "M", "L"])[d.order_bag], "items": d.order_items,
        "t_arrive": d.order_t, "deadline_s": d.order_deadline,
        "station": slots[sim.o_station], "t_intake": sim.o_intake, "t_left_station": sim.o_left,
        "t_done": sim.o_done, "exception": sim.o_exception, "inserted": sim.o_inserted,
    })
    df["on_time"] = df["t_done"] <= df["deadline_s"]
    df["lead_min"] = (df["t_done"] - df["t_arrive"]) / 60
    df["late_min"] = ((df["t_done"] - df["deadline_s"]) / 60).clip(lower=0)
    return df


def daily_table(res: pd.DataFrame) -> pd.DataFrame:
    g = res.groupby("order_date")
    out = pd.DataFrame({
        "orders": g.size(),
        "on_time_pct": g["on_time"].mean().mul(100).round(1),
        "last_done": g["t_done"].max().map(_fmt),
        "exceptions": g["exception"].sum(),
    })
    w = res.pivot_table(index="order_date", columns="wave", values="on_time", aggfunc="mean").mul(100).round(1)
    w.columns = [f"{c}_on_time_pct" for c in w.columns]
    return out.join(w).reset_index()


def hourly_table(sim: Simulator, res: pd.DataFrame) -> pd.DataFrame:
    H = int(np.nanmax(res["t_done"]) // 3600) + 1
    idx = np.arange(H)
    n_st, n_rb = len(sim.st), sim.n_rb
    arr_h = (res["t_arrive"] // 3600).astype(int)
    done_h = (res["t_done"] // 3600).astype(int)
    df = pd.DataFrame({"hour": idx, "time": [(_T0 + pd.Timedelta(hours=int(h))).strftime("%m/%d %H:00") for h in idx]})
    df["inflow_orders"] = np.bincount(arr_h, minlength=H)[:H]
    df["inflow_units"] = np.bincount(arr_h, weights=res["items"], minlength=H)[:H]
    df["units_processed"] = sim.acc_units.a[:H].sum(axis=1)
    df["orders_done"] = np.bincount(done_h, minlength=H)[:H]
    df["backlog_orders"] = df["inflow_orders"].cumsum() - df["orders_done"].cumsum()
    df["uph_per_station"] = (df["units_processed"] / n_st).round(1)
    for k, name in enumerate(ARM_STATES):
        df[f"arm_{name}_pct"] = (sim.acc_arm.a[:H, k] / (3600 * n_st) * 100).round(1)
    for k, name in enumerate(ROBOT_STATES):
        df[f"robot_{name}_pct"] = (sim.acc_robot.a[:H, k] / (3600 * max(n_rb, 1)) * 100).round(1)
    df["charger_util_pct"] = (sim.acc_charger.a[:H, 0] / (3600 * max(len(sim.ch_slots), 1)) * 100).round(1)
    df["station_queue_avg"] = (sim.acc_queue.a[:H].sum(axis=1) / 3600 / n_st).round(2)
    return df


def window_metrics(sim: Simulator, h0: int, h1: int) -> dict:
    n_st, n_rb, hrs = len(sim.st), sim.n_rb, h1 - h0
    arm = sim.acc_arm.a[h0:h1].sum(axis=0) / (3600 * hrs * n_st)
    rb = sim.acc_robot.a[h0:h1].sum(axis=0) / (3600 * hrs * max(n_rb, 1))
    units = sim.acc_units.a[h0:h1].sum()
    q = sim.acc_queue.a[h0:h1].sum(axis=0) / (3600 * hrs)
    return {
        "window": f"{_fmt(h0 * 3600.0)}~{_fmt(h1 * 3600.0)[-5:]}",
        "units": int(units),
        "station_effective_uph": round(units / (hrs * n_st), 1),
        "arm_pct": {ARM_STATES[k]: _pct(arm[k]) for k in range(4)},
        "robot_pct": {ROBOT_STATES[k]: _pct(rb[k]) for k in range(4)},
        "charger_util_pct": _pct(sim.acc_charger.a[h0:h1, 0].sum() / (3600 * hrs * max(len(sim.ch_slots), 1))),
        "station_queue_avg": {s.slot: round(float(q[s.i]), 2) for s in sim.st},
    }


def station_table(sim: Simulator) -> pd.DataFrame:
    return pd.DataFrame([{
        "slot": s.slot, "bag": "SML"[s.bag], "units": s.units, "bags": s.bags_used, "tries": s.tries,
    } for s in sim.st])


def normal_week_factor(res: pd.DataFrame, peak_day: str = "11/11") -> float:
    """측정 주(피크 포함) → 평시 주 환산 계수 = (피크일 제외 6일 평균 × 7) / 측정 주 합계.

    측정 주는 11/9~11/15 7일. G35 복제로 11/16에 접수되는 소수 주문은 11/15 물량의 일부로 보고
    일수(6일)는 늘리지 않는다.
    """
    other = res[res["order_date"] != peak_day]
    return float(len(other) / 6 * 7 / len(res))


def opex_for(sim: Simulator, res: pd.DataFrame) -> dict:
    """연간 OPEX: bag 비용은 '평시 주 × 52주' 기준(측정 주 × 52 값도 함께 제시)."""
    bags = {}
    for s in sim.st:
        bags[s.bag_name] = bags.get(s.bag_name, 0) + s.bags_used
    f = normal_week_factor(res)
    base = opex(sim.cfg, bags, bag_week_factor=f)
    raw = opex(sim.cfg, bags, bag_week_factor=1.0)
    return {**base, "bag_week_factor": round(f, 4), "weekly_bags": bags,
            "opex_if_every_week_like_measured": raw["opex"]}


def stop_table(sim: Simulator) -> pd.DataFrame:
    df = pd.DataFrame(sim.stop_log, columns=["station", "reason", "t_start", "t_end"])
    df["cause"] = df["reason"].map(STOP_CAUSE)
    df["hours"] = (df["t_end"] - df["t_start"]) / 3600
    df["shift"] = np.where([is_night(t) for t in df["t_start"]], "야간", "주간")
    df["start"] = df["t_start"].map(_fmt)
    df["end"] = df["t_end"].map(_fmt)
    return df.sort_values("t_start").reset_index(drop=True)


def staff_table(sim: Simulator) -> pd.DataFrame:
    req = pd.DataFrame(sim.staff_requests, columns=["kind", "arg", "t_occur"])
    jobs = pd.DataFrame(sim.staff_jobs, columns=["kind", "arg", "t_occur", "t_start", "t_end"])
    df = req.merge(jobs, on=["kind", "arg", "t_occur"], how="left")
    df["job"] = df["kind"].map(lambda k: STAFF_JOBS[k][2])
    df["shift"] = np.where([is_night(t) for t in df["t_occur"]], "야간", "주간")
    df["wait_min"] = (df["t_start"] - df["t_occur"]) / 60
    for c in ("t_occur", "t_start", "t_end"):
        df[c.replace("t_", "") + "_at"] = df[c].map(_fmt)
    return df


def s2_summary(stops: pd.DataFrame, staff: pd.DataFrame, res: pd.DataFrame, n_days: int) -> dict:
    causes = ["롤", "잼", "로봇팔고장", "패드"]
    night = stops[stops["shift"] == "야간"].groupby("cause")["hours"].sum()
    allh = stops.groupby("cause")["hours"].sum()
    by_kind = (staff.groupby(["job", "shift"]).size().unstack(fill_value=0) if len(staff)
               else pd.DataFrame())
    return {
        "4-3_night_stop_station_hours": {c: round(float(night.get(c, 0.0)), 1) for c in causes},
        "stop_station_hours_all": {c: round(float(allh.get(c, 0.0)), 1) for c in causes},
        "4-4_exceptions_per_day": round(float(res["exception"].sum()) / n_days, 1),
        "4-4_interventions_per_day": round(len(staff) / n_days, 1),
        "night_interventions_per_day": round(float((staff["shift"] == "야간").sum()) / n_days, 1),
        "interventions_by_job": {j: {k: int(v) for k, v in r.items()} for j, r in by_kind.iterrows()},
        "staff_wait_min_avg": round(float(staff["wait_min"].mean()), 1) if len(staff) else 0.0,
    }


def summarize(sim: Simulator, res: pd.DataFrame, daily: pd.DataFrame, elapsed_s: float) -> dict:
    dd = daily.set_index("order_date")

    def day(dt: str) -> dict:
        if dt not in dd.index:
            return {}
        r = dd.loc[dt]
        return {"on_time_pct": r["on_time_pct"], "W4_on_time_pct": r.get("W4_on_time_pct"),
                "last_done": r["last_done"]}

    late = res[~res["on_time"]]
    return {
        "name": sim.cfg.name, "scenario": sim.cfg.scenario,
        "orders": int(len(res)), "on_time_pct_week": _pct(res["on_time"].mean()),
        "late_orders": int(len(late)), "exceptions": int(res["exception"].sum()),
        "days": {k: day(k) for k in dd.index},
        "peak_window_1111": window_metrics(sim, *PEAK_WINDOW),
        "last_order_done": _fmt(np.nanmax(res["t_done"])),
        "staff_jobs": len(sim.staff_jobs),
        "capex": capex(sim.cfg),
        "opex": opex_for(sim, res),
        "events": sim.n_ev, "elapsed_s": round(elapsed_s, 1),
    }


def save_run(sim: Simulator, elapsed_s: float, out_root: Path = RUNS_DIR) -> tuple[Path, dict]:
    out = out_root / sim.cfg.name
    out.mkdir(parents=True, exist_ok=True)
    res = order_results(sim)
    daily = daily_table(res)
    hourly = hourly_table(sim, res)
    summ = summarize(sim, res, daily, elapsed_s)
    stops, staff = stop_table(sim), staff_table(sim)
    summ["s2"] = s2_summary(stops, staff, res, n_days=res["order_date"].nunique())
    sim.cfg.to_json(out / "config.json")
    w = lambda df, n: df.to_csv(out / n, index=False, encoding="utf-8-sig")  # noqa: E731
    w(stops, "stops.csv")
    w(staff, "staff_jobs.csv")
    w(res, "orders_result.csv")
    w(daily, "daily.csv")
    w(hourly, "hourly.csv")
    w(station_table(sim), "stations.csv")
    (out / "kpi.json").write_text(json.dumps(summ, ensure_ascii=False, indent=2, default=str),
                                  encoding="utf-8")
    if sim.cfg.record_log:                    # F4 애니메이션용 로그(parquet)
        tt = np.array(sim.t_times)
        pd.DataFrame({
            "task": np.arange(len(sim.t_order)), "order_id": sim.d.order_id[np.array(sim.t_order)],
            "station": [sim.st[i].slot for i in sim.t_station], "robot": sim.t_robot,
            "bin_id": sim.d.bin_id[np.array(sim.t_bin)],
            "t_assign": tt[:, 0], "t_at_bin": tt[:, 1], "t_at_station": tt[:, 2],
            "t_dock": tt[:, 3], "t_undock": tt[:, 4], "t_end": tt[:, 5],
        }).to_parquet(out / "tasks.parquet", index=False)
        pd.DataFrame(sim.arm_log, columns=["station_idx", "t", "state"]).assign(
            station=lambda x: [sim.st[i].slot for i in x["station_idx"]]
        ).to_parquet(out / "arm_log.parquet", index=False)
        pd.DataFrame(sim.charge_log, columns=["robot", "charger", "t_leave", "t_arrive"]).to_parquet(
            out / "charge_log.parquet", index=False)
        pd.DataFrame(sim.fault_log, columns=["robot", "recovery", "t_start", "t_end"]).to_parquet(
            out / "robot_fault_log.parquet", index=False)
    return out, summ
