"""투자 판단 기준 페이지.

판단 기준(필수·권장)과 기준값을 한곳에 두고, 같은 기준으로
  ① 공식 엔진(S2 정밀 엔진) 최종안과 모든 실행 결과(out/runs/*/kpi.json)
  ② 웹 상세 시나리오(3D 화면의 현재 구성 — 설비 빠른 조작을 바꾸면 즉시 반영)
를 판정한다. 필수 기준 하나라도 미달 → 보류, 필수 충족 + 권장 미달 → 조건부 승인, 모두 충족 → 승인.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from kafc.fc.catalog import CenterCfg, capex_center, default_center, staff_cost
from kafc.fc.improve import UTIL_NAME, peak_util
from kafc.sim.config import COST
from kafc.sim.risk import w4_slack_min

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "out" / "runs"
FINAL, G35 = "R4_wip10", "R10_S14_w8_dv25"

# 기준: key, 목표, 지표, 비교, 기본값, 단위, 기본 구분, 근거
CRITERIA = [
    ("capex", "① 투자비", "1단계 CAPEX (SW·통합 포함)", "≤", 470.0, "억", "필수", "문제지·05_비용단가 — 1단계 승인 한도, 넘으면 재심의"),
    ("payback", "① 투자비", "단순 회수기간 (현행 수작업 820원/주문 대비)", "≤", 7.0, "년", "권장", "팀 기준 — 할인·감가상각 미반영"),
    ("ontime", "② 정시출고", "11/11 피크일 정시출고율", "≥", 99.5, "%", "필수", "TF장 — 빅세일 하루의 대규모 지연이 1년 성과를 지움"),
    ("w4", "② 정시출고", "W4 도착보장 마감(03:30) 여유", "≥", 60.0, "분", "권장", "팀 기준 — 마감 직전 완료는 고장 1건에 무너짐"),
    ("night", "③ 무인화", "야간(20–08시) 인적 개입", "≤", 20.0, "건/일", "권장", "설비 엔지니어 — 밤에 누가 갈아 끼우나"),
    ("util", "④ 강건성", "설비 최대 가동률 (피크) — 운영 구간 80~90%", "≤", 90.0, "%", "권장", "80~90%를 운영 구간으로 가정 — 90%를 넘으면 고장 1건에 대기열이 급증"),
    ("g35", "④ 강건성", "2028 +35% (2단계 증설 후) 11/11 정시출고율", "≥", 99.5, "%", "권장", "재무팀 — 확장 여지를 남기지 않으면 2028년에 더 비싼 값"),
]


def _crit_table() -> dict:
    """기준값·구분 편집 → {key: (기준값, 구분)}."""
    st.session_state.setdefault("inv_crit", {c[0]: (c[4], c[6]) for c in CRITERIA})
    cur = st.session_state.inv_crit
    df = pd.DataFrame([{"목표": c[1], "지표": c[2], "비교": c[3], "기준값": cur[c[0]][0], "단위": c[5], "구분": cur[c[0]][1],
                        "근거": c[7]} for c in CRITERIA])
    ed = st.data_editor(df, hide_index=True, width="stretch", disabled=["목표", "지표", "비교", "단위", "근거"],
                        column_config={"구분": st.column_config.SelectboxColumn(options=["필수", "권장", "참고"]),
                                       "기준값": st.column_config.NumberColumn(format="%.1f")}, key="inv_editor")
    out = {c[0]: (float(ed.iloc[i]["기준값"]), ed.iloc[i]["구분"]) for i, c in enumerate(CRITERIA)}
    st.session_state.inv_crit = out
    return out


def _ok(key: str, val, crit: dict):
    if val is None:
        return None
    thr = crit[key][0]
    op = next(c[3] for c in CRITERIA if c[0] == key)
    return val <= thr + 1e-9 if op == "≤" else val >= thr - 1e-9


def _verdict(checks: dict, crit: dict) -> tuple[str, list, list]:
    hard = [k for k, v in checks.items() if v is False and crit[k][1] == "필수"]
    soft = [k for k, v in checks.items() if v is False and crit[k][1] == "권장"]
    return ("보류" if hard else "조건부 승인" if soft else "승인"), hard, soft


def _payback(k: dict):
    op = k.get("opex") or {}
    if not op:
        return None
    orders_y = k["orders"] * op["bag_week_factor"] * 52
    save = orders_y * COST["manual_won_per_order"] / 1e8 - (op["opex"] - op["bags"])
    return round(k["capex"]["capex"] / save, 1) if save > 0 else None


def official_metrics(k: dict) -> dict:
    pw = k.get("peak_window_1111", {})
    arm, rob = (pw.get("arm_pct") or {}).get("가동"), (pw.get("robot_pct") or {}).get("작업")
    utils = {"로봇팔(가동)": arm, "보관 로봇(작업)": rob, "충전기": pw.get("charger_util_pct")}
    utils = {a: b for a, b in utils.items() if b is not None}
    return {"capex": k["capex"]["capex"], "payback": _payback(k), "ontime": k["days"].get("11/11", {}).get("on_time_pct"),
            "w4": w4_slack_min(k), "night": (k.get("s2") or {}).get("night_interventions_per_day"),
            "util": max(utils.values()) if utils else None, "_utils": utils}


@st.cache_data(show_spinner=False)
def _load_runs(stamp: float) -> dict:
    out = {}
    for p in sorted(RUNS.glob("*/kpi.json")):
        try:
            out[p.parent.name] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return out


def _fmt(v, unit=""):
    return "—" if v is None else (f"{v:,.1f}{unit}" if isinstance(v, float) else f"{v}{unit}")


def _verdict_box(title: str, verdict: str, hard: list, soft: list):
    name = {c[0]: c[2] for c in CRITERIA}
    msg = f"**{title} → {verdict}**"
    if hard:
        msg += "  \n필수 미달: " + ", ".join(name[k] for k in hard)
    if soft:
        msg += "  \n권장 미달(승인 조건으로 관리): " + ", ".join(name[k] for k in soft)
    (st.error if verdict == "보류" else st.warning if verdict == "조건부 승인" else st.success)(msg)


def _check_table(m: dict, crit: dict, na: dict | None = None) -> pd.DataFrame:
    rows = []
    for key, goal, metric, op, _, unit, _, _ in CRITERIA:
        v = m.get(key)
        ok = _ok(key, v, crit)
        rows.append({"목표": goal, "지표": metric, "값": (na or {}).get(key) if v is None and na and key in na else _fmt(v, unit),
                     "기준": f"{op} {crit[key][0]:g}{unit}", "구분": crit[key][1],
                     "판정": "—" if ok is None or crit[key][1] == "참고" else ("충족" if ok else "미달")})
    return pd.DataFrame(rows)


PLAN1 = FINAL                          # 1안: 470억 한도 안의 최적안 (가동률 무관) = 보고서 최종안
PLAN2 = "R7b_st12_rb200_ch20_wip10"     # 2안: 470억을 조금 넘더라도 가동률 80~90% (round7b, 시드 3회)


def _cfg(name: str) -> dict:
    p = RUNS / name / "config.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _plan2(runs: dict, crit: dict) -> tuple[str | None, pd.DataFrame]:
    """2안 후보: 정시출고 필수 충족 + 피크 최대 가동률 ≤ 가동률 기준 → CAPEX 최소."""
    rows = []
    for name, k in runs.items():
        if "capex" not in k or "days" not in k or k.get("scenario") != "S2" or name.startswith("R6_") or "_seed" in name:
            continue
        m = official_metrics(k)
        if m["util"] is None or not _ok("ontime", m["ontime"], crit):
            continue
        c = _cfg(name)
        rows.append({"실행": name, "스테이션": len(c.get("stations", {})), "로봇": c.get("n_robots"), "충전기": len(c.get("chargers", [])),
                     "WIP": c.get("wip"), "CAPEX": m["capex"], "470 대비": round(m["capex"] - 470, 1), "피크 최대 가동률 %": m["util"],
                     "가동률 기준": "충족" if _ok("util", m["util"], crit) else "미달", "W4 여유(분)": m["w4"], "야간 개입/일": m["night"]})
    df = pd.DataFrame(rows)
    if df.empty:
        return None, df
    df = df.assign(_o=(df["가동률 기준"] != "충족").astype(int)).sort_values(["_o", "CAPEX"]).drop(columns="_o")
    ok = df[df["가동률 기준"] == "충족"]
    return (ok.iloc[0]["실행"] if len(ok) else None), df


def _seed_range(runs: dict, name: str) -> str:
    vals = [official_metrics(runs[n])["util"] for n in runs if n == name or n.startswith(name + "_seed")]
    vals = [v for v in vals if v is not None]
    return "—" if len(vals) < 2 else f"{min(vals)}~{max(vals)}% ({len(vals)}회)"


def plans_view(runs: dict, crit: dict):
    lim, ut = crit["capex"][0], crit["util"][0]
    st.markdown(f"**1안** — {lim:g}억 한도 안의 최적안 (가동률과 관계없이) · "
                f"**2안** — {lim:g}억을 조금 넘더라도 피크 최대 가동률 {ut:g}% 이내(운영 구간 80~{ut:g}%)를 여유 있게 지키는 구성")
    cheapest, cand = _plan2(runs, crit)
    p2 = PLAN2 if PLAN2 in runs else cheapest
    edge = cheapest if cheapest not in (None, p2) and runs[cheapest]["capex"]["capex"] <= lim else None
    if PLAN1 not in runs:
        st.info(f"{PLAN1} 실행 결과 없음")
        return
    cols, data = [], {}
    for label, name in [("1안", PLAN1), ("2안", p2), ("참고: 한도 내 경계안", edge)]:
        if name is None:
            continue
        k, c = runs[name], _cfg(name)
        m = official_metrics(k)
        u = m["_utils"]
        data[label] = {
            "근거 실행": name,
            "스테이션 (bag S/M/L)": f"{len(c['stations'])}대 ({'/'.join(str(list(c['stations'].values()).count(b)) for b in 'SML')})",
            "로봇 구매 / 충전기": f"{c['n_robots']}대 / {len(c['chargers'])}기",
            "동시 투입(WIP) · 야간 인력": f"{c['wip']} · {c['staff_night']}명",
            "1단계 CAPEX": f"{m['capex']}억",
            f"{lim:g}억 대비": f"{m['capex'] - lim:+.1f}억",
            "단순 회수기간": _fmt(m["payback"], "년"),
            "11/11 정시출고율": _fmt(m["ontime"], "%"),
            "W4 마감 여유": _fmt(m["w4"], "분"),
            "야간 인적 개입": _fmt(m["night"], "건/일"),
            "로봇팔 가동": _fmt(u.get("로봇팔(가동)"), "%"),
            "보관 로봇 작업": _fmt(u.get("보관 로봇(작업)"), "%"),
            "충전기 가동": _fmt(u.get("충전기"), "%"),
            "피크 최대 가동률": _fmt(m["util"], "%"),
            "시드 3회 최대 가동률 범위": _seed_range(runs, name),
        }
        # 판정: 1안은 CAPEX 한도 필수·가동률 참고, 2안은 가동률 필수·CAPEX 초과 허용
        c1 = dict(crit)
        if label == "2안":
            c1["capex"] = (lim, "참고")
        chk = {key: _ok(key, m.get(key), c1) for key in ("capex", "payback", "ontime", "w4", "night", "util") if c1[key][1] != "참고"}
        v, hard, soft = _verdict({a: b for a, b in chk.items() if b is not None}, c1)
        data[label]["판정 (해당 안의 규칙)"] = v + (" — 미달: " + ", ".join(hard + soft) if hard + soft else "")
        cols.append(label)
    st.dataframe(pd.DataFrame(data), width="stretch")
    if p2 and p2 in runs:
        d = runs[p2]["capex"]["capex"] - runs[PLAN1]["capex"]["capex"]
        st.markdown(f"**트레이드오프:** 2안은 1안보다 CAPEX **{d:+.1f}억**을 더 써서 피크 최대 가동률을 "
                    f"{official_metrics(runs[PLAN1])['util']}% → {official_metrics(runs[p2])['util']}%로 하향. "
                    f"{lim:g}억 한도를 넘는 {runs[p2]['capex']['capex'] - lim:.1f}억은 재무팀 재심의 대상")
    if edge:
        e = official_metrics(runs[edge])
        st.info(f"**참고 — 한도 내 경계안 {edge}:** {e['capex']}억으로 한도 안이면서 피크 최대 가동률 {e['util']}%로 {ut:g}% 기준도 "
                f"충족. 단 여유 {ut - e['util']:.1f}%p뿐이라(시드별 {_seed_range(runs, edge)}) 고장·성능 미달 시 즉시 기준 초과. "
                "2안은 이 구성에 로봇 +10대·충전기 +4기를 더해 보관 로봇·충전기 가동률을 80%대 초반·70% 아래로 낮춘 안")
    if not p2:
        st.warning(f"가동률 {ut:g}% 이내를 만족하는 실행 없음 — 후보 실행(alternatives/round7_util90.json) 필요")
    st.caption("판정 규칙: 1안·경계안은 위 기준표 그대로(CAPEX 한도 필수, 가동률 권장 → 넘으면 승인 조건), 2안은 가동률을 필수로 두고 CAPEX 한도 초과 허용. "
               "가동률은 11/11 12–16시(R10 피크 포화 구간)의 로봇팔·보관 로봇·충전기 중 최댓값")
    with st.expander(f"2안 후보 — 정시출고 기준을 충족한 S2 실행 {len(cand)}건 (가동률 기준 충족 → CAPEX 낮은 순)"):
        st.dataframe(cand, hide_index=True, width="stretch")


def _cmp(name: str) -> dict:
    for f in ("round10_roadmap", "round9_peak_divert_min", "round8_peak_divert"):
        p = ROOT / "out" / "compare" / f"{f}.csv"
        if p.exists():
            d = pd.read_csv(p, encoding="utf-8-sig").set_index("name")
            if name in d.index:
                return d.loc[name].to_dict()
    return {}


def roadmap_view():
    """2028 +35%(G35) 확장 — 확장 1안(로봇 구매) vs 확장 2안(피크 운영 조정 + 물량 분산 → 3차 로봇)."""
    from kafc.sim.decision import roadmap
    try:
        rm = roadmap()
    except FileNotFoundError:
        st.info("out/compare/round10_roadmap.csv  없음 — alternatives/round8~10 배치 먼저 실행")
        return
    d = lambda k, key="on_time_pct": k["days"]["11/11"][key]  # noqa: E731
    st.caption("로봇 피크 임차는 공급사가 피크 시즌에 대수를 확약이 어려워 제외. 같은 G35 물량에서 두 확장안을 공식 엔진으로 비교")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### 확장 1안 — 로봇 구매")
        st.metric("2028 추가 CAPEX", f"{rm['buy_add']}억", f"누적 {rm['buy']}억", delta_color="off")
        st.markdown(f"스테이션 10→13 · 로봇 180→234 · 충전기 16→20을 한 번에 증설. G35 11/11 **{d(rm['k_buy'])}%** (W4 {d(rm['k_buy'], 'W4_on_time_pct')}%). "
                    "운영 변화 없음, 대신 큰 금액을 2028년에 한꺼번에 집행.")
    with c2:
        st.markdown("#### 확장 2안 — 피크 운영 조정 + 물량 분산 (권고)")
        st.metric("2차 추가 CAPEX", f"{rm['p2_add']}억", f"누적 {rm['p2']}억", delta_color="off")
        st.markdown(f"스테이션 +4 · 충전기 +6만 증설하고, 피크 3일(11/10~12)은 **WIP 10→8** 운영 + **일반 주문 25%를 3PL로 분산** "
                    f"(11/11 {rm['div_1111']:,}건 = 자동화 주문의 {rm['div_pct_1111']}%, 3일 {rm['div_3d']:,}건, 위탁비 약 {rm['div_cost']}억/년 [가정 4,000원/건]). "
                    f"G35 11/11 **{d(rm['k_p2'])}%** (W4 {d(rm['k_p2'], 'W4_on_time_pct')}%).")
    st.markdown("##### 단계별 투자 — 물량 증가 단계별 조치")
    steps = pd.DataFrame([
        ["1차 (2027 개장)", "최종안 F+WIP10", f"{rm['fin']}", "-", "기준 물량 ~ +5%", "+5%까지 11/11 100% · +10%면 W4 91.5%"],
        ["2차 (물량 +5% 넘기 전)", "스테이션 +4 · 충전기 +6", f"{rm['p2']}", f"+{rm['p2_add']}", "+25%까지 분산 없이", "+30%면 W4 88.4% → 피크 WIP 8로 97.2%"],
        ["2차 + 피크 운영", "피크 3일 WIP 8 + 일반 주문 25% 3PL 분산", f"{rm['p2']}", "운영비만", "+35% (G35)", f"11/11 {d(rm['k_p2'])}% · W4 {d(rm['k_p2'], 'W4_on_time_pct')}%"],
        ["3차 (분산이 상시화되면)", "로봇 +36대 (180→216)", f"{rm['p3']}", f"+{rm['p3_add']}", "+35%를 분산 없이", f"11/11 {d(rm['k_p3'])}% · W4 {d(rm['k_p3'], 'W4_on_time_pct')}%"],
    ], columns=["단계", "투자·운영", "누적 CAPEX(억)", "추가(억)", "감당 물량", "근거 (G35·공식 엔진)"])
    st.dataframe(steps, hide_index=True, width="stretch")
    st.markdown("##### 피크 운영 조정 — 무엇이 효과 있었나 (스테이션 14·충전기 22, G35)")
    rows = []
    for n, lab in [("R6b_G6_st14_rb180_norent", "운영 그대로"), ("R8_S14_ops", "WIP 12 + 야간 2명 + 선제교체 2회"),
                   ("R9_S14_w8", "피크 WIP 8"), ("R9_S14_dv20", "일반 20% 분산"), ("R9_S14_w8_dv20", "WIP 8 + 일반 20% 분산"),
                   ("R10_S14_w8_dv25", "WIP 8 + 일반 25% 분산 (채택)"), ("R9_S14_dv35", "일반 35% 분산")]:
        k = runs_kpi(n)
        if k:
            c = _cmp(n)
            rows.append([lab, d(k), d(k, "W4_on_time_pct"), (0 if pd.isna(c.get("diverted_1111", 0)) else int(c.get("diverted_1111", 0))), (k.get("s2") or {}).get("night_interventions_per_day")])
    st.dataframe(pd.DataFrame(rows, columns=["피크 운영", "11/11 정시율(%)", "W4(%)", "11/11 분산(건)", "야간 개입(건/일)"]), hide_index=True, width="stretch")
    st.caption("WIP를 올리면(12) 로봇이 셀 앞에서 더 오래 기다려 오히려 악화(로봇이 병목), 피크에 WIP를 8로 낮추면 로봇 회전이 빨라져 개선. "
               "분산 대상은 도착보장이 아닌 '일반' 주문(마감 여유가 큰 주문)이며, 주문 ID 해시로 고정 선택해 재현됩니다(kafc/sim/data.py subset).")


def runs_kpi(name: str) -> dict | None:
    p = RUNS / name / "kpi.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def page_invest():
    from webapp import style
    style.title("투자 판단 기준", "투자비 · 정시출고 · 무인화 · 강건성 — 1안 · 2안 판정", "DECISION")
    st.caption("상충하는 네 목표(투자비 · 정시출고 · 무인화 · 강건성)를 판단 기준으로 고정하고, 공식 엔진 결과와 웹 상세 시나리오를 같은 잣대로 판정. "
               "**판정 규칙:** 필수 기준 하나라도 미달 → 보류 · 필수 충족 + 권장 미달 → 조건부 승인(미달 항목을 승인 조건으로) · 모두 충족 → 승인. "
               "기준값과 구분(필수/권장/참고)은 표에서 바로 수정 가능")
    crit = _crit_table()

    runs = _load_runs(max((p.stat().st_mtime for p in RUNS.glob("*/kpi.json")), default=0))
    t0, tr, t1, t2, t3 = st.tabs(["1안 · 2안 비교", "2028 확장 로드맵", "공식 엔진 최종안 (S2)", "웹 상세 시나리오 (현재 구성)", "전체 실행 판정표"])

    # ---------------------------------------------------------------- 1안 · 2안
    with t0:
        plans_view(runs, crit)

    # ---------------------------------------------------------------- 2028 확장 로드맵
    with tr:
        roadmap_view()

    # ---------------------------------------------------------------- ① 공식 엔진 최종안
    with t1:
        if FINAL not in runs:
            st.info(f"{FINAL} 실행 결과 없음 — F2·F3에서 실행")
        else:
            k = runs[FINAL]
            m = official_metrics(k)
            g = runs.get(G35)
            if g:
                m["g35"] = g["days"].get("11/11", {}).get("on_time_pct")
            checks = {key: (_ok(key, m.get(key), crit) if crit[key][1] != "참고" else None) for key in crit}
            v, hard, soft = _verdict({a: b for a, b in checks.items() if b is not None}, crit)
            _verdict_box(f"최종안 F+WIP10 ({FINAL})", v, hard, soft)
            st.dataframe(_check_table(m, crit), hide_index=True, width="stretch")
            st.caption("가동률은 공식 지표 정의(R10)의 11/11 피크 포화 구간(12:00–16:00) 상태 비율: "
                       + " · ".join(f"{a} {b}%" for a, b in m["_utils"].items())
                       + f". 2028 +35%는 확장 2안 2차 {G35}(스테이션 +4, 충전기 +6, 피크 3일 WIP 8 + 일반 주문 25% 3PL 분산) 결과.")
            if "util" in hard + soft:
                st.markdown("가동률 기준을 함께 만족하는 대안은 **전체 실행 판정표** 탭에서 같은 기준으로 비교 가능")

    # ---------------------------------------------------------------- ② 웹 상세 시나리오
    with t2:
        cfg = CenterCfg.from_dict(st.session_state["fc_cfg"]) if "fc_cfg" in st.session_state else default_center()
        cx = capex_center(cfg)
        R = st.session_state.get("fc_res")
        stale = R is None or R["cfg"] != cfg.to_dict()
        hw = cx["total"] / 1.12
        opex = round((hw - 143.0) * 0.05 + staff_cost(cfg), 1)
        m = {"capex": cx["r11_scope"]}
        na = {"payback": "공식 엔진 기준", "w4": "공식 엔진 기준", "night": "공식 엔진 기준", "g35": "공식 엔진 기준"}
        if R is not None and not stale:
            r = R["res"]
            m["ontime"] = min(r["pack_on_time_pct"] or 0, r["ship_on_time_pct_all"] or 0)
            pu = peak_util(r)
            m["util"] = max(pu.values()) if pu else None
        else:
            na.update({"ontime": "재실행 필요", "util": "재실행 필요"})
        checks = {key: _ok(key, m.get(key), crit) for key in ("capex", "ontime", "util") if crit[key][1] != "참고"}
        v, hard, soft = _verdict({a: b for a, b in checks.items() if b is not None}, crit)
        if stale and v != "보류":
            st.info(f"**{cfg.name} → 판정 대기** — CAPEX는 기준 충족. 정시출고율·가동률은 시뮬레이션 실행 후 판정")
        else:
            _verdict_box(cfg.name, v, hard, soft)
        a, b, c, d = st.columns(4)
        a.metric("1단계 CAPEX (R11 범위)", f"{cx['r11_scope']}억", "한도 470억 " + ("이내" if cx["r11_scope"] <= 470 else "초과"),
                 delta_color="normal" if cx["r11_scope"] <= 470 else "inverse")
        b.metric("센터 전체 CAPEX [가정 포함]", f"{cx['total']}억")
        c.metric("연간 운영비 [가정]", f"{opex}억", f"현장 인건비 {staff_cost(cfg)}억", delta_color="off")
        d.metric("정시출고율 (포장·출고 중 낮은 값)", _fmt(m.get("ontime"), "%"))
        if stale:
            st.warning("3D 화면의 구성 변경 후 미실행 — CAPEX·운영비는 현재 구성 기준, 정시출고율·가동률은 "
                       "3D 시뮬레이션 화면에서 ▶ 시뮬레이션 실행 후 반영")
        st.dataframe(_check_table(m, crit, na), hide_index=True, width="stretch")
        if R is not None and not stale:
            pu = peak_util(R["res"])
            st.dataframe(pd.DataFrame({"설비": [UTIL_NAME.get(k, k) for k in pu], "시간대별 최대 가동률 %": list(pu.values()),
                                       "판정": ["충족" if x <= crit["util"][0] + 1e-9 else "미달" for x in pu.values()]}),
                         hide_index=True, width="stretch")
        st.markdown("**CAPEX 구성 (억원)** — 3D 화면 좌측 '설비 빠른 조작' ±1 조작 시 이 표와 판정에 즉시 반영")
        st.dataframe(pd.DataFrame({"영역": list(cx.keys()), "CAPEX(억)": [float(v) for v in cx.values()]}), hide_index=True, width="stretch")
        st.caption("상세 시나리오는 입고~출고 전 공정을 포함하며, 포장 셀(피스피킹 + 오토배거 폴리백) 외 설비 단가·인원 단가(R11 기술인력 단가를 현장 인력에 적용)는 [가정]. "
                   "회수기간·W4 여유·야간 개입·+35% 대응은 공식 엔진(랙→bag 범위, 문제지 R10~R11)으로만 판정")

    # ---------------------------------------------------------------- ③ 전체 실행 판정표
    with t3:
        rows = []
        for name, k in runs.items():
            if "capex" not in k or "days" not in k:
                continue
            m = official_metrics(k)
            checks = {key: _ok(key, m.get(key), crit) for key in ("capex", "payback", "ontime", "w4", "night", "util")
                      if crit[key][1] != "참고"}
            v, hard, soft = _verdict({a: b for a, b in checks.items() if b is not None}, crit)
            rows.append({"실행": name, "시나리오": k.get("scenario"), "판정": v, "CAPEX": m["capex"], "회수(년)": m["payback"],
                         "11/11 정시 %": m["ontime"], "W4 여유(분)": m["w4"], "야간 개입/일": m["night"],
                         "피크 최대 가동률 %": m["util"], "미달 항목": ", ".join(hard + soft)})
        df = pd.DataFrame(rows)
        if df.empty:
            st.info("실행 결과 없음")
        else:
            order = {"승인": 0, "조건부 승인": 1, "보류": 2}
            df = df.sort_values(["판정", "CAPEX"], key=lambda s: s.map(order) if s.name == "판정" else s)
            st.caption("모든 공식 엔진 실행을 위 기준으로 판정합니다(+35% 기준은 실행 쌍이 필요해 제외). 가동률은 11/11 12–16시 로봇팔·로봇·충전기 중 최댓값.")
            st.dataframe(df, hide_index=True, width="stretch")
