"""⑦ 투자 권고·벤더 보증 조건·기대효과·부록 C 답안표 생성.

모든 수치는 정제 결과(out/clean), 실행 결과(out/runs/*/kpi.json), 이벤트표·PoC에서 읽어 계산한다.
python -m kafc.sim.decision  → out/report/ (decision.md, answer_sheet.md/.csv, guarantees.csv, benefit.csv)

권고 문구(승인/조건부/보류, 조건)는 판단이므로 DECISION 상수에 두고, 그 안의 수치만 결과에서 채운다.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import OUT_DIR, ROOT
from ..loader import read_raw
from .config import COST, SimConfig
from .risk import load_kpi, w4_slack_min
from .stats import RUNS_DIR

REPORT_DIR = ROOT / "out" / "report"

# 실행 이름(보고서 근거)
RUN = {
    "S0": "B0_S0", "S1": "B0_S1", "S2": "B0_S2",
    "final": "R4_wip10", "g35_final": "R6_G0_final", "g35_phase2": "R10_S14_w8_dv25", "g35_buy": "R6_G2_st13_rb234_ch20", "g35_phase3": "R10_S14_rb216",
    "night_absent": "R6_W5_night_absent", "pfail2": "R6_W2_pfail2.0",
    "plan2": "R7b_st12_rb200_ch20_wip10", "edge": "R7b_st12_rb190_ch16_wip10",
}
# 2028 확장안(임차 없음). 2안 2차의 피크 물량 분산 건수는 batch 비교표(out/compare/round10_roadmap.csv)에서 읽는다.
THREEPL_WON_PER_ORDER = 4000   # [가정] 피크 3일 3PL 위탁 처리비(원/주문) — 데이터에 단가 없음


def roadmap() -> dict:
    """확장 1안(로봇 구매) · 확장 2안(피크 운영 조정 + 물량 분산 → 3차 로봇 증설) 수치."""
    fin = load_kpi(RUN["final"])
    rd = pd.read_csv(ROOT / "out" / "compare" / "round10_roadmap.csv", encoding="utf-8-sig").set_index("name")
    p2 = rd.loc[RUN["g35_phase2"]]
    b, k2, k3 = load_kpi(RUN["g35_buy"]), load_kpi(RUN["g35_phase2"]), load_kpi(RUN["g35_phase3"])
    div = int(399294 - p2["orders"])
    return {"fin": fin["capex"]["capex"], "buy": b["capex"]["capex"], "p2": k2["capex"]["capex"], "p3": k3["capex"]["capex"],
            "buy_add": round(b["capex"]["capex"] - fin["capex"]["capex"], 1),
            "p2_add": round(k2["capex"]["capex"] - fin["capex"]["capex"], 1),
            "p3_add": round(k3["capex"]["capex"] - k2["capex"]["capex"], 1),
            "div_1111": int(p2["diverted_1111"]), "div_3d": div,
            "div_pct_1111": round(100 * p2["diverted_1111"] / 116426, 1),
            "div_cost": round(div * THREEPL_WON_PER_ORDER / 1e8, 2),
            "k_buy": b, "k_p2": k2, "k_p3": k3}


UTIL_BAND = (80.0, 90.0)   # 설비 운영 구간(피크 최대 가동률). 90% 초과 → 고장 1건에 대기열 급증


def _peak_utils(k: dict) -> dict:
    """R10 피크 포화 구간(11/11 12–16시) 로봇팔 가동·로봇 작업·충전기 가동 비율."""
    pw = k["peak_window_1111"]
    return {"로봇팔": pw["arm_pct"]["가동"], "보관 로봇": pw["robot_pct"]["작업"], "충전기": pw["charger_util_pct"]}


def _payback(k: dict) -> float | None:
    op = k["opex"]
    save = k["orders"] * op["bag_week_factor"] * 52 * COST["manual_won_per_order"] / 1e8 - (op["opex"] - op["bags"])
    return round(k["capex"]["capex"] / save, 1) if save > 0 else None


def _seed_utils(name: str) -> list:
    return [max(_peak_utils(load_kpi(p.name)).values()) for p in sorted(RUNS_DIR.glob(name + "*"))
            if p.name == name or p.name.startswith(name + "_seed")]


def plans_md() -> list:
    """투자안 선택지: 1안(470억 내 최적, 가동률 무관) / 2안(소폭 초과, 가동률 80~90%) / 참고 경계안."""
    lim, hi = COST["phase1_limit"], UTIL_BAND[1]
    rows = [("1안 — 한도 내 최적", RUN["final"]), ("2안 — 가동률 80~90%", RUN["plan2"]), ("참고 — 한도 내 경계안", RUN["edge"])]
    ks = {n: load_kpi(n) for _, n in rows}
    cs = {n: SimConfig.from_json(RUNS_DIR / n / "config.json") for _, n in rows}
    line = lambda cells: "| " + " | ".join(str(c) for c in cells) + " |"  # noqa: E731
    out = [
        "## 투자안 선택지 — 1안 / 2안 (설비 가동률 운영 구간 80~90%)", "",
        f"가동률 100%는 대기열이 끝없이 길어지는 지점 → 피크 최대 가동률 {UTIL_BAND[0]:g}~{hi:g}%를 운영 구간으로 설정. "
        "가동률은 R10 피크 포화 구간(11/11 12:00~16:00)의 로봇팔 가동·보관 로봇 작업·충전기 가동 비율 중 최댓값. "
        "**1안**은 470억 한도 안의 최적안(가동률과 관계없이), **2안**은 한도를 조금 넘더라도 모든 설비를 운영 구간 안에 두는 구성.", "",
        line(["구분"] + [r[0] for r in rows]), line(["---"] * 4),
        line(["근거 실행"] + [n for _, n in rows]),
        line(["스테이션 (bag S/M/L)"] + [f"{len(cs[n].stations)}대 ({'/'.join(str(list(cs[n].stations.values()).count(b)) for b in 'SML')})" for _, n in rows]),
        line(["로봇 구매 / 충전기 / WIP"] + [f"{cs[n].n_robots}대 / {len(cs[n].chargers)}기 / {cs[n].wip}" for _, n in rows]),
        line(["1단계 CAPEX"] + [f"**{ks[n]['capex']['capex']}억** ({ks[n]['capex']['capex'] - lim:+.1f})" for _, n in rows]),
        line(["연 OPEX"] + [f"{ks[n]['opex']['opex']}억" for _, n in rows]),
        line(["단순 회수기간(인건비 기준)"] + [f"{_payback(ks[n])}년" for _, n in rows]),
        line(["11/11 정시출고율 / W4"] + [f"{ks[n]['days']['11/11']['on_time_pct']}% / {ks[n]['days']['11/11']['W4_on_time_pct']}%" for _, n in rows]),
        line(["W4 마감(03:30) 여유"] + [f"{w4_slack_min(ks[n]):.0f}분" for _, n in rows]),
        line(["야간 인적 개입"] + [f"{ks[n]['s2']['night_interventions_per_day']}건/일" for _, n in rows]),
        line(["가동률 로봇팔 / 보관 로봇 / 충전기"] + [" / ".join(f"{v}%" for v in _peak_utils(ks[n]).values()) for _, n in rows]),
        line(["피크 최대 가동률 (시드별)"] + [
            f"**{max(_peak_utils(ks[n]).values())}%**" + (f" ({min(u)}~{max(u)}%, {len(u)}회)" if len(u := _seed_utils(n)) > 1 else "")
            for _, n in rows]),
        "",
    ]
    k1, k2, ke = (ks[n] for _, n in rows)
    u1, u2, ue = (max(_peak_utils(k).values()) for k in (k1, k2, ke))
    c2, ce = cs[RUN["plan2"]], cs[RUN["edge"]]
    out += [
        f"- **1안**은 가장 싸고(한도 대비 {lim - k1['capex']['capex']:.1f}억 여유) 정시출고율도 지키지만, 피크 로봇팔 가동률 {u1}%로 "
        f"운영 구간 초과. 고장·성능 미달이 겹치면 즉시 대기열 누적 → 승인 조건(벤더 UPH 보증·2단계 증설 예약)으로 관리 필요.",
        f"- **2안**은 스테이션 {len(c2.stations)}대·로봇 {c2.n_robots}대·충전기 {len(c2.chargers)}기로 모든 설비를 {u2}% 이하로 운영. "
        f"1안 대비 CAPEX {k2['capex']['capex'] - k1['capex']['capex']:+.1f}억, 한도 {k2['capex']['capex'] - lim:.1f}억 초과로 **재무 재심의 필요**. "
        f"대신 W4 여유가 {w4_slack_min(k1):.0f}분 → {w4_slack_min(k2):.0f}분으로 확대, 2단계 슬롯 중 P11·P15를 1단계에서 선사용.",
        f"- **경계안**(로봇 {ce.n_robots}대·충전기 {len(ce.chargers)}기)은 {ke['capex']['capex']}억으로 한도 안이면서 {ue}%로 기준 충족, "
        f"단 여유 {hi - ue:.1f}%p뿐이어서 미채택. 2안은 여기에 로봇 {c2.n_robots - ce.n_robots}대·충전기 {len(c2.chargers) - len(ce.chargers)}기를 더해 "
        "보관 로봇·충전기 가동률을 80%대 초반·70% 아래로 낮춘 안.",
        f"- 로봇만 증설 시 효과 미미: WIP 14에서 로봇 190→220대로 늘려도 보관 로봇 가동률은 "
        f"{_peak_utils(load_kpi('R4_st12_rb190'))['보관 로봇']}%→{_peak_utils(load_kpi('R7_st12_rb220_ch22'))['보관 로봇']}%"
        f"(CAPEX {load_kpi('R7_st12_rb220_ch22')['capex']['capex']}억). "
        f"동시 투입 주문 수(WIP)를 10으로 낮춰 로봇 수요 자체를 줄인 것이 2안의 핵심.",
        f"- **권고:** 1단계 한도 준수가 절대 조건이면 1안 조건부 승인, 재무팀이 한도 +{k2['capex']['capex'] - lim:.1f}억 재심의 가능 시 "
        "피크 강건성 확보를 위해 2안 우선.", "",
    ]
    return out


# =========================================================================== 기대효과
def benefit() -> pd.DataFrame:
    """현행 수작업(820원/주문) 대비 연간 효과. 할인·감가상각·금융비용 미반영 단순 비교."""
    clean = json.loads((OUT_DIR / "summary.json").read_text(encoding="utf-8"))
    rows = []
    for label, run in [("2027 개장(1단계 최종안)", RUN["final"]), ("2028 물량 +35%(2단계 포함)", RUN["g35_phase2"])]:
        k = load_kpi(run)
        op = k["opex"]
        f = op["bag_week_factor"]
        orders_y = k["orders"] * f * 52                      # 자동화 처리 주문(평시 주 × 52주)
        manual = orders_y * COST["manual_won_per_order"] / 1e8
        opex_ex_bag = op["opex"] - op["bags"]
        save_labor = manual - opex_ex_bag                    # 포장재는 수작업에도 드므로 제외한 비교
        save_cons = manual - op["opex"]                      # 보수적: 자동화 bag 비용까지 차감
        capex = k["capex"]["capex"]
        rows.append({
            "구분": label, "근거 실행": run,
            "자동화 처리 주문(만 건/년)": round(orders_y / 1e4, 1),
            "수작업 대체 인건비(억/년)": round(manual, 1),
            "자동화 OPEX(억/년)": op["opex"], "그중 bag(억/년)": op["bags"],
            "절감액 — 인건비 기준(억/년)": round(save_labor, 1),
            "절감액 — 보수적(억/년)": round(save_cons, 1),
            "누적 CAPEX(억)": capex,
            "단순 회수기간(년) 인건비 기준": round(capex / save_labor, 1) if save_labor > 0 else None,
            "단순 회수기간(년) 보수적": round(capex / save_cons, 1) if save_cons > 0 else None,
        })
    # 자동화 불가 주문(수작업 잔존)
    valid = clean["1-1_valid_orders"]
    cov = clean["1-2_automatable_pct"] / 100
    k = load_kpi(RUN["final"])
    f = k["opex"]["bag_week_factor"]
    manual_left = valid * (1 - cov) * f * 52
    rows.append({"구분": "자동화 불가 주문(수작업 잔존, 2027)", "근거 실행": "out/clean/summary.json",
                 "자동화 처리 주문(만 건/년)": round(manual_left / 1e4, 1),
                 "수작업 대체 인건비(억/년)": round(manual_left * COST["manual_won_per_order"] / 1e8, 1)})
    return pd.DataFrame(rows)


# =========================================================================== 벤더 보증
def _wilson_lower(s: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return float("nan")
    p = s / n
    den = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - r) / den


def guarantees() -> pd.DataFrame:
    rows = []
    est = pd.read_csv(OUT_DIR / "poc_estimates.csv", encoding="utf-8-sig")
    for _, r in est.iterrows():
        lo = _wilson_lower(int(r["successes"]), int(r["trials"]))
        rows.append({
            "구분": "로봇팔", "지표": f"1회 파지 성공률 — {r['packaging_type']}",
            "목표(보증값)": f"≥ {r['p_success'] * 100:.1f}%", "하한(미달 시 패널티)": f"< {lo * 100:.1f}%",
            "측정 방법": "WES·셀 로그 전수, 포장형태별 월간 집계(월 300회 이상 시도 형태만 판정)",
            "근거": f"PoC {int(r['trials'])}회 추정치 / 95% 신뢰하한. 실패 2배 시 예외 주문 7배(what-if)",
        })
    fin = load_kpi(RUN["final"])
    uph = fin["peak_window_1111"]["station_effective_uph"]
    g_uph = int(uph // 10 * 10 - 10)
    s0 = load_kpi(RUN["S0"])["peak_window_1111"]["station_effective_uph"]
    rows.append({
        "구분": "스테이션", "지표": "피크 4시간 스테이션 실효 처리량(UPH)",
        "목표(보증값)": f"≥ {g_uph}", "하한(미달 시 패널티)": f"< {g_uph - 30}",
        "측정 방법": "피크일 12~16시 bag 투입 상품 수 ÷ (4h × 가동 스테이션 수), 로봇팔 공급대기 ≤ 10% 조건",
        "근거": f"최종안 S2 시뮬레이션 {uph} UPH. 벤더 주장 600은 B0 규칙(S0)에서도 {s0}",
    })
    # 이벤트표에서 시뮬레이션이 가정한 고장·잼 수준 → 이보다 나쁘면 계획이 깨짐
    j = read_raw("bagger_jams")
    j["n"] = j["bag_seq_no"].astype(int)
    exposure = j.groupby("station_slot")["n"].max().sum()
    tech = (j["recovery_type"].str.strip().str.upper() == "TECH").sum()
    auto_share = 1 - tech / len(j)
    rows.append({
        "구분": "폴리배거", "지표": "잼 자동복구 비율 / 인력복구 잼 발생률",
        "목표(보증값)": f"자동복구 ≥ {auto_share * 100:.1f}%, 인력복구 잼 ≤ {tech / exposure * 1e4:.2f}건/만 bag",
        "하한(미달 시 패널티)": "목표의 1.5배 초과 발생",
        "측정 방법": "폴리배거 이벤트 로그(잼 시각·복구유형·복구시간), 월간 bag 배출 수 대비",
        "근거": "시뮬레이션 입력 이벤트표 수준. 야간 인력 부재 시 잼 야간 정지가 최대 원인(what-if)",
    })
    rf = read_raw("robot_faults")
    t = pd.to_datetime(rf["fault_time"].str.strip())
    days = (t.max() - t.min()).total_seconds() / 86400
    n_rb = rf["robot_id"].nunique()
    n_rb = max(n_rb, rf["robot_id"].str[1:].astype(int).max())
    rtech = (rf["recovery_type"].str.strip().str.upper() == "TECH").sum()
    rows.append({
        "구분": "Skypod 로봇", "지표": "인력복구 고장률 / 복구시간",
        "목표(보증값)": f"인력복구 고장 ≤ {rtech / (n_rb * days) * 1000:.1f}건/천 대·일, 자동복구 ≤ 120 s, 인력복구 ≤ 15분",
        "하한(미달 시 패널티)": "고장률 1.5배 초과 또는 가용률 < 99%",
        "측정 방법": "로봇별 고장 로그(시각·복구유형·복구완료), 월간",
        "근거": f"이벤트표 R001~R{n_rb:03d}, {days:.1f}일 수준(시뮬레이션 가정). 벤더 발표 가용률 99%",
    })
    af = read_raw("arm_faults")
    ta = pd.to_datetime(af["fault_time"].str.strip())
    adays = (ta.max() - ta.min()).total_seconds() / 86400
    rows.append({
        "구분": "로봇팔", "지표": "셀 고장률 / 복구시간",
        "목표(보증값)": f"고장 ≤ {len(af) / (20 * adays) * 7:.2f}건/셀·주, 자동복구 ≤ 90 s, 인력복구 ≤ 12분",
        "하한(미달 시 패널티)": "고장률 1.5배 초과",
        "측정 방법": "셀 고장 로그, 월간",
        "근거": "이벤트표 수준(시뮬레이션 가정)",
    })
    w3 = load_kpi("R6_W3_roll0.8")
    rows.append({
        "구분": "소모품", "지표": "롤당 실제 bag 수",
        "목표(보증값)": "≥ 공칭의 95% (S 2,375 / M 1,710 / L 1,140)", "하한(미달 시 패널티)": "< 공칭의 80%",
        "측정 방법": "롤 교체 시 배출 bag 카운터 기록",
        "근거": f"롤 −20% what-if에서도 정시출고 {w3['on_time_pct_week']}%, 인적 개입만 증가 → 80%를 하한으로",
    })
    return pd.DataFrame(rows)


# =========================================================================== 권고
def decision_md(ben: pd.DataFrame, gua: pd.DataFrame) -> str:
    s0, s1, s2 = (load_kpi(RUN[k]) for k in ("S0", "S1", "S2"))
    fin, g0, g4 = load_kpi(RUN["final"]), load_kpi(RUN["g35_final"]), load_kpi(RUN["g35_phase2"])
    rm = roadmap()
    na, pf = load_kpi(RUN["night_absent"]), load_kpi(RUN["pfail2"])
    d = lambda k, day, f="on_time_pct": k["days"][day][f]  # noqa: E731
    ns = s2["s2"]["4-3_night_stop_station_hours"]
    cfg = SimConfig.from_json(RUNS_DIR / RUN["final"] / "config.json")
    b27 = ben.iloc[0]
    lines = [
        "# ⑦ 투자 권고 — K-AFC 1호", "",
        "## 권고: **조건부 승인**", "",
        f"벤더 기준안 B0 **그대로는 승인 불가.** 벤더 주장값(S0) 11/11 정시출고율 {d(s0, '11/11')}% → "
        f"PoC 성능·고장·소모품·야간 무인 운영 반영 시(S2) 11/11 {d(s2, '11/11')}%, W4 {d(s2, '11/11', 'W4_on_time_pct')}%, "
        f"11/12 {d(s2, '11/12')}%로 붕괴. 같은 투자 범위에서 구성·정책을 고친 최종안은 S2 전 일자 "
        f"{fin['on_time_pct_week']}%, CAPEX {fin['capex']['capex']}억(한도 470억)으로 목표 달성.", "",
        "### 핵심 조건 3가지 (7-1)", "",
        f"1. **수정 구성으로 계약** — bag 배분 S4/M3/L3, WIP {cfg.wip}, 롤 스플라이서·그리퍼 옵션, 야간 기술인력 1명 + 예비 호출 체계, "
        f"19시 선제 교체. CAPEX {fin['capex']['capex']}억 / 연 OPEX {fin['opex']['opex']}억. "
        f"야간 인력이 없으면 11/11 {d(na, '11/11')}%, 11/12 {d(na, '11/12')}%로 재붕괴 → 야간 인력은 협상 불가 조건.",
        "2. **벤더 성능 보증 계약** — 포장형태별 파지 성공률, 피크 실효 UPH, 잼·고장률·복구시간, 롤 수량을 아래 기준값·측정 방법으로 보증, "
        f"미달 시 패널티·무상 보완. (파지 실패가 PoC의 2배가 되면 예외 주문 {pf['s2']['4-4_exceptions_per_day']}건/일, "
        f"야간 개입 {pf['s2']['night_interventions_per_day']}건/일)",
        f"3. **2차·3차 확장 여지 확보** — 스테이션 슬롯 P07·P11·P13·P15와 충전기 슬롯 6개의 공간·배선을 1단계에 예약. "
        f"2028년 +35%에서 1단계 그대로는 11/11 {d(g0, '11/11')}%(W4 {d(g0, '11/11', 'W4_on_time_pct')}%)이며, "
        f"2차 투자(스테이션 +4, 충전기 +6, 추가 CAPEX {rm['p2_add']}억) + 피크 3일 WIP 8 + 일반 주문 25% 3PL 분산(11/11 {rm['div_1111']:,}건)으로 "
        f"{d(g4, '11/11')}%(W4 {d(g4, '11/11', 'W4_on_time_pct')}%) 회복. 분산 없이 버티려면 3차 투자로 로봇 +36대({rm['p3_add']}억).", "",
        *plans_md(),
        "## 경영진 세 질문에 대한 답", "",
        f"**Q1. 벤더 제안대로 사면 11.11에도 도착보장 마감을 지킬 수 있는가?** — 불가. 벤더 주장 성능(S0)에서도 W4 {d(s0, '11/11', 'W4_on_time_pct')}%, "
        f"스테이션 실효 {s0['peak_window_1111']['station_effective_uph']} UPH로 600 미달(WIP 6 제한으로 로봇팔 공급대기 "
        f"{s0['peak_window_1111']['arm_pct']['공급대기']}%). PoC 성능(S1)이면 W4 {d(s1, '11/11', 'W4_on_time_pct')}%, 현실 운영(S2)이면 W4 "
        f"{d(s2, '11/11', 'W4_on_time_pct')}%.", "",
        f"**Q2. 사람이 없는 밤에는 무엇이 멈추고, 어떤 주문이 늦어지는가?** — bag 롤 소진(야간 정지 {ns['롤']} 스테이션·시간), "
        f"폴리배거 잼({ns['잼']}), 흡착 패드({ns['패드']})가 08시까지 미복구. W3·W4부터 지연, 밤새 쌓인 백로그가 익일로 이월되어 "
        f"11/12 접수분까지 {d(s2, '11/12')}%. 정지 후 대기 로봇의 배터리 소진으로 아침 충전 쏠림도 발생.", "",
        f"**Q3. 2028년 물량이 35% 늘어도 확장으로 대응할 수 있는가? 지금 무엇을 사고 무엇을 나중에 사야 하는가?** — 대응 가능. "
        f"1단계는 최종안({fin['capex']['capex']}억)만 투자. "
        f"확장 1안은 2028년에 로봇 54대·스테이션 3대·충전기 4기를 일괄 구매하는 안(+{rm['buy_add']}억, 누적 {rm['buy']}억, 11/11 {d(rm['k_buy'], '11/11')}%). "
        f"확장 2안(권고)은 2차에 스테이션 4대·충전기 6기만 구매(+{rm['p2_add']}억) 피크 3일만 WIP 8 운영과 일반 주문 25% 3PL 분산(3일 {rm['div_3d']:,}건, "
        f"위탁비 약 {rm['div_cost']}억/년 [가정 4,000원/건])으로 11/11 {d(g4, '11/11')}% 유지, 물량 +25% 초과로 분산이 상시화되면 3차에 로봇 36대 구매"
        f"(+{rm['p3_add']}억, 누적 {rm['p3']}억, 분산 없이 11/11 {d(rm['k_p3'], '11/11')}%). 로봇 임차는 공급 확약이 어려워 제외.", "",
        "## 벤더 계약 성능 보증 조건 (7-2)", "",
        "| 구분 | 지표 | 목표(보증값) | 하한(패널티) | 측정 방법 | 근거 |", "|---|---|---|---|---|---|",
    ]
    for _, g in gua.iterrows():
        lines.append(f"| {g['구분']} | {g['지표']} | {g['목표(보증값)']} | {g['하한(미달 시 패널티)']} | {g['측정 방법']} | {g['근거']} |")
    lines += [
        "", "## 현행 수작업 대비 기대효과 (과장 없이)", "",
        "| 구분 | 자동화 처리 주문(만 건/년) | 수작업 대체 인건비 | 자동화 OPEX | 절감(인건비 기준) | 절감(보수적) | 누적 CAPEX | 단순 회수(년) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for _, b in ben.iloc[:2].iterrows():
        lines.append(f"| {b['구분']} | {b['자동화 처리 주문(만 건/년)']} | {b['수작업 대체 인건비(억/년)']}억 | {b['자동화 OPEX(억/년)']}억 | "
                     f"{b['절감액 — 인건비 기준(억/년)']}억 | {b['절감액 — 보수적(억/년)']}억 | {b['누적 CAPEX(억)']}억 | "
                     f"{b['단순 회수기간(년) 인건비 기준']}~{b['단순 회수기간(년) 보수적']} |")
    left = ben.iloc[2]
    lines += [
        "",
        f"- 자동화 처리 주문은 측정 주를 평시 주로 환산(계수 {load_kpi(RUN['final'])['opex']['bag_week_factor']})해 52주를 곱함. 피크 주를 그대로 52배 하면 과대 계상.",
        "- '인건비 기준'은 수작업 단가(피킹+포장 인건비)에 포장재가 없으므로 자동화 bag 비용을 뺀 비교, '보수적'은 bag 비용까지 차감한 비교.",
        f"- 자동화 불가 주문(유효 주문의 {round(100 - json.loads((OUT_DIR / 'summary.json').read_text(encoding='utf-8'))['1-2_automatable_pct'], 1)}%, "
        f"연 {left['자동화 처리 주문(만 건/년)']}만 건, 수작업 {left['수작업 대체 인건비(억/년)']}억/년)은 수작업 라인이 계속 필요하며 위 절감에서 제외.",
        "- 할인율·감가상각·금융비용·개장 초기 안정화(램프업)·인력 재배치 비용은 미반영 단순 회수기간. 벤더가 말한 '학습에 의한 성공률 개선'은 근거 부족으로 미반영.",
        "",
    ]
    return "\n".join(lines)


# =========================================================================== 부록 C 답안표
def answer_sheet(gua: pd.DataFrame) -> pd.DataFrame:
    c = json.loads((OUT_DIR / "summary.json").read_text(encoding="utf-8"))
    est = pd.read_csv(OUT_DIR / "poc_estimates.csv", encoding="utf-8-sig")
    defects = pd.read_csv(OUT_DIR / "defect_report.csv", encoding="utf-8-sig")
    s0, s1, s2 = (load_kpi(RUN[k]) for k in ("S0", "S1", "S2"))
    fin, g0, g4 = load_kpi(RUN["final"]), load_kpi(RUN["g35_final"]), load_kpi(RUN["g35_phase2"])
    rm = roadmap()
    cfg = SimConfig.from_json(RUNS_DIR / RUN["final"] / "config.json")
    d = lambda k, day, f="on_time_pct": k["days"][day][f]  # noqa: E731
    pw0 = s0["peak_window_1111"]
    reasons = list(c["1-3_na_reasons_pct_of_valid"].items())[:2]
    stq = pw0["station_queue_avg"]
    l_q = np.mean([stq[s] for s, b in SimConfig().stations.items() if b == "L"])
    o_q = np.mean([stq[s] for s, b in SimConfig().stations.items() if b != "L"])
    ns2 = s2["s2"]["4-3_night_stop_station_hours"]
    mix = "/".join(str(sum(1 for b in cfg.stations.values() if b == k)) for k in "SML")
    pol = cfg.policy
    rows = [
        ("1-1", "정제 후 유효 주문 수", "건", f"{c['1-1_valid_orders']:,}"),
        ("1-2", "자동화 라인 처리 가능 주문 비율", "%", f"{c['1-2_automatable_pct']}"),
        ("1-3", "자동화 불가 사유 상위 2개", "사유: %", ", ".join(f"{k}: {v}" for k, v in reasons)),
        ("1-4", "bag 크기 구성비 S/M/L", "%", "/".join(str(c["1-4_bag_mix_pct"][b]) for b in "SML")),
        ("1-5", "11/11 자동화 대상 주문 수 / 상품 수", "건 / 개",
         f"{c['1-5_1111_automatable_orders_units'][0]:,} / {c['1-5_1111_automatable_orders_units'][1]:,}"),
        ("1-6", "데이터 결함 유형 수와 처리 규칙", "유형 수, 요약",
         f"{c['1-6_defect_types']}종 — " + "; ".join(f"{r.defect}→{r.rule}" for r in defects[defects['kind'] == '결함'].head(6).itertuples()) + " 외"),
        ("2-1", "이동시간 검증 일치 건수", "건", c["2-1_travel_match"].split("/")[0] + " / 40"),
        ("2-2", "bag 판정 검증 일치 건수", "건", c["2-2_bag_match"].split("/")[0] + " / 32"),
        ("2-3", "PoC 1회 시도 성공확률(7개 포장형태)과 제외 데이터", "%",
         ", ".join(f"{r.packaging_type} {r.p_success * 100:.1f}" for r in est.itertuples())
         + " / 제외: 10/14 00~14시 조명 간섭 220회, 결과 공란 12건은 이송시간·실패유형으로 복원, 파지시간 이상 8건은 시간 통계에서만 제외"),
        ("2-4", "PoC 비전·파지 평균 시간", "s",
         ", ".join(f"{r.packaging_type} {r.vision_mean_s:.2f}·{r.grasp_mean_s:.2f}" for r in est.itertuples())),
        ("3-1", "S0 · 11/10 정시출고율", "%", f"{d(s0, '11/10')}"),
        ("3-2", "S0 · 11/11 정시출고율 (전체 / W4)", "%", f"{d(s0, '11/11')} / {d(s0, '11/11', 'W4_on_time_pct')}"),
        ("3-3", "S0 · 11/11 접수 주문의 최종 완료 시각", "MM/DD HH:MM", d(s0, "11/11", "last_done")),
        ("3-4", "S0 · 피크 포화 구간 스테이션 실효 UPH", "units/h", f"{pw0['station_effective_uph']}"),
        ("3-5", "S0 · 로봇팔 가동률 / 공급 대기 / 로봇 작업 중", "%",
         f"{pw0['arm_pct']['가동']} / {pw0['arm_pct']['공급대기']} / {pw0['robot_pct']['작업']}"),
        ("3-6", "S0 · 병목 판정", "서술",
         f"WIP 6 상한으로 인한 빈 공급 부족이 1차 병목: 로봇팔 공급대기 {pw0['arm_pct']['공급대기']}%인데 로봇 유휴 "
         f"{pw0['robot_pct']['유휴']}%, 충전기 가동 {pw0['charger_util_pct']}% → 장비가 아니라 정책이 묶음. "
         f"2차로 bag 배분: L 스테이션 2대가 상시 포화(대기열 {l_q:.2f}대 vs 기타 {o_q:.2f}대), 지연 주문 전부가 11/11 W4 L bag"),
        ("4-1", "S1 · 11/11 정시출고율 (전체 / W4)", "%", f"{d(s1, '11/11')} / {d(s1, '11/11', 'W4_on_time_pct')}"),
        ("4-2", "S2(B0 인력안) · 11/10 / 11/11 / 11/12", "%", f"{d(s2, '11/10')} / {d(s2, '11/11')} / {d(s2, '11/12')}"),
        ("4-3", "S2 · 주간 합계 야간 설비 정지시간 원인별", "스테이션·시간",
         ", ".join(f"{k} {v}" for k, v in ns2.items())),
        ("4-4", "S2 · 일평균 예외 주문 수 / 인적 개입 건수", "건",
         f"{s2['s2']['4-4_exceptions_per_day']} / {s2['s2']['4-4_interventions_per_day']}"),
        ("5-1", "최종안 구성", "서술",
         f"스테이션 {len(cfg.stations)}대 bag S/M/L={mix} ({', '.join(f'{k}:{v}' for k, v in sorted(cfg.stations.items(), key=lambda x: int(x[0][1:])))}), "
         f"로봇 {cfg.n_robots}, 충전기 {len(cfg.chargers)}, WIP {cfg.wip}, 스플라이서·그리퍼, 주간 {cfg.staff_day}·야간 {cfg.staff_night}명, "
         f"{'·'.join(map(str, pol.get('preempt_hours', [])))}시 선제 교체(롤 잔량<{int(pol.get('preempt_roll_frac', 0) * 100)}%, 패드>{int(pol.get('preempt_pad_frac', 0) * 100)}%)"),
        ("5-2", "최종안 CAPEX / 연간 OPEX", "억 원", f"{fin['capex']['capex']} / {fin['opex']['opex']}"),
        ("5-3", "최종안 S2 · 11/10 / 11/11 (W4)", "%",
         f"{d(fin, '11/10')} / {d(fin, '11/11')} (W4 {d(fin, '11/11', 'W4_on_time_pct')})"),
        ("5-4", "최종안 야간 인원 / 일평균 야간 인적 개입", "명 / 건", f"{cfg.staff_night} / {fin['s2']['night_interventions_per_day']}"),
        ("6-1", "최종안 G35 · 11/11 (전체 / W4)", "%", f"{d(g0, '11/11')} / {d(g0, '11/11', 'W4_on_time_pct')}"),
        ("6-2", "2단계 확장안", "서술, 억 원, %",
         f"확장 2안 2차: 스테이션 +4(P07:L, P11:S, P13:S, P15:M), 충전기 +6, 피크 3일 WIP 8 + 일반 주문 25% 3PL 분산 / 추가 CAPEX "
         f"{round(g4['capex']['capex'] - fin['capex']['capex'], 1)} / G35 11/11 {d(g4, '11/11')} (W4 {d(g4, '11/11', 'W4_on_time_pct')})"),
        ("6-3", "리스크 Top 5", "표", "out/compare/risk_register.md 참조(야간 인력 부재, 물량 성장, 파지 성능 저하, 충전기 고장, 롤 성능 미달)"),
        ("7-1", "투자 권고와 핵심 조건 3개", "서술",
         "조건부 승인 — ① 수정 구성(재배분·WIP 10·스플라이서·그리퍼·야간 1명) ② 벤더 성능 보증 계약 ③ 2차·3차 확장 슬롯 예약"),
        ("7-2", "벤더 계약 성능 보증 조건", "서술",
         f"{len(gua)}개 지표(파지 성공률 7종, 피크 UPH, 잼, 로봇·로봇팔 고장, 롤 수량) — out/report/decision.md 표"),
    ]
    return pd.DataFrame(rows, columns=["ID", "항목", "단위·형식", "답"]).assign(근거="")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    ben, gua = benefit(), guarantees()
    ben.to_csv(REPORT_DIR / "benefit.csv", index=False, encoding="utf-8-sig")
    gua.to_csv(REPORT_DIR / "guarantees.csv", index=False, encoding="utf-8-sig")
    md = decision_md(ben, gua)
    (REPORT_DIR / "decision.md").write_text(md, encoding="utf-8")
    ans = answer_sheet(gua)
    ans.to_csv(REPORT_DIR / "answer_sheet.csv", index=False, encoding="utf-8-sig")
    lines = ["# 부록 C 핵심 답안표 (시스템 산출값)", "",
             "| ID | 항목 | 단위·형식 | 답 | 근거 |", "|---|---|---|---|---|"]
    lines += [f"| {r['ID']} | {r['항목']} | {r['단위·형식']} | {r['답']} | |" for _, r in ans.iterrows()]
    (REPORT_DIR / "answer_sheet.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(md)
    print("\n".join(lines))
    print(f"\n저장: {REPORT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
