"""K-AFC 1호 투자판단 시뮬레이션 웹 서비스 (F1~F7).

실행:  streamlit run webapp/app.py
화면의 모든 수치는 kafc 패키지(정제·엔진)가 만든 out/clean, out/runs, out/compare, out/report 산출물에서 읽는다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kafc.config import OUT_DIR, CleanPolicy  # noqa: E402
from kafc.sim.config import B0_CHARGERS, B0_STATIONS, COST, SimConfig, capex, opex  # noqa: E402
from webapp import anim  # noqa: E402

RUNS = ROOT / "out" / "runs"
COMPARE = ROOT / "out" / "compare"
REPORT = ROOT / "out" / "report"
JOBS = ROOT / "out" / "web_jobs"
T0 = pd.Timestamp("2026-11-09")
DAYS = ["11/09", "11/10", "11/11", "11/12", "11/13", "11/14", "11/15"]

st.set_page_config(page_title="K-AFC 1호 투자판단", page_icon=":material/inventory_2:", layout="wide")


# =========================================================================== 공통
def read_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def csv(p: Path, **kw) -> pd.DataFrame:
    return pd.read_csv(p, encoding="utf-8-sig", **kw)


def run_names() -> list[str]:
    if not RUNS.exists():
        return []
    rs = [d for d in RUNS.iterdir() if (d / "kpi.json").exists()]
    return [d.name for d in sorted(rs, key=lambda d: d.stat().st_mtime, reverse=True)]


def default_run(names: list[str]) -> int:
    for pref in ("FINAL_S2", "R4_wip10", "B0_S2"):
        if pref in names:
            return names.index(pref)
    return 0


def kpi(name: str) -> dict:
    return read_json(RUNS / name / "kpi.json")


def fmt(v, suf=""):
    return "—" if v is None or (isinstance(v, float) and v != v) else f"{v}{suf}"


# =========================================================================== F1
def page_data():
    style.title("데이터 적재 · 검증", "원천 데이터 정제 · 결함 진단 · 자동화 커버리지", "F1")
    p = OUT_DIR / "summary.json"
    with st.expander("정제 정책을 바꿔 다시 실행 (약 1~2분)", expanded=not p.exists()):
        c1, c2, c3 = st.columns(3)
        zero = c1.selectbox("수량 0 주문 라인", ["drop_line", "drop_order"], help="라인만 제거 / 주문 전체 제거")
        frag = c2.selectbox("파손주의 공란 처리", ["Y", "N"], help="Y = 보수적으로 파손주의 취급")
        g35 = c3.checkbox("G35 복제 주문도 생성", value=True)
        binchk = c1.checkbox("가용 빈 없는 SKU 주문은 자동화 불가", value=True)
        keep = c2.checkbox("PoC 이상 구간(10/14 오전) 포함", value=False)
        if st.button("정제 실행", type="primary"):
            from kafc.pipeline import run, save
            pol = CleanPolicy(zero_qty=zero, fragile_blank_as=frag, require_usable_bin=binchk)
            if keep:
                pol.poc_exclude_windows = []
            with st.spinner("원천 데이터 정제·판정 중…"):
                save(run(pol, g35=g35, verbose=False))
            st.success("정제 완료 — out/clean 갱신")
    if not p.exists():
        st.info("정제 결과 없음 — 위에서 정제 실행")
        return
    s = read_json(p)
    c = st.columns(5)
    c[0].metric("1-1 유효 주문", f"{s['1-1_valid_orders']:,}")
    c[1].metric("1-2 자동화 가능", f"{s['1-2_automatable_pct']}%")
    o, u = s["1-5_1111_automatable_orders_units"]
    c[2].metric("1-5 11/11 자동화 주문", f"{o:,}", f"상품 {u:,}개", delta_color="off")
    c[3].metric("1-6 결함 유형", f"{s['1-6_defect_types']}종")
    c[4].metric("2-1 / 2-2 검증", f"{s['2-1_travel_match'].split('/')[0]}/40 · {s['2-2_bag_match'].split('/')[0]}/32")

    a, b = st.columns(2)
    na = pd.DataFrame(list(s["1-3_na_reasons_pct_of_valid"].items()), columns=["사유", "비율(%)"])
    a.subheader("1-3 자동화 불가 사유 (유효 주문 대비 %)")
    a.altair_chart(alt.Chart(na).mark_bar().encode(x="비율(%):Q", y=alt.Y("사유:N", sort="-x"),
                                                   tooltip=["사유", "비율(%)"]), width="stretch")
    mix = pd.DataFrame(list(s["1-4_bag_mix_pct"].items()), columns=["bag", "비율(%)"])
    b.subheader("1-4 bag 크기 구성비")
    b.altair_chart(alt.Chart(mix).mark_arc(innerRadius=50).encode(
        theta="비율(%):Q", color=alt.Color("bag:N", sort=["S", "M", "L"]), tooltip=["bag", "비율(%)"]),
        width="stretch")
    if "daily_automatable" in s:
        st.subheader("일별 자동화 대상 주문")
        st.dataframe(pd.DataFrame(s["daily_automatable"]).T if isinstance(s["daily_automatable"], dict)
                     else pd.DataFrame(s["daily_automatable"]), width="stretch")

    st.subheader("1-6 데이터 결함·처리 규칙")
    st.dataframe(csv(OUT_DIR / "defect_report.csv"), width="stretch", hide_index=True)
    st.subheader("2-3 · 2-4 PoC 추정치")
    st.dataframe(csv(OUT_DIR / "poc_estimates.csv"), width="stretch", hide_index=True)
    t1, t2 = st.tabs(["2-1 이동시간 검증", "2-2 bag 판정 검증"])
    t1.dataframe(csv(OUT_DIR / "verify_travel.csv"), width="stretch", hide_index=True)
    t2.dataframe(csv(OUT_DIR / "verify_bag.csv"), width="stretch", hide_index=True)


# =========================================================================== F2 · F3
@st.cache_resource
def job_table() -> dict:
    return {}


def start_job(cfg: SimConfig) -> None:
    JOBS.mkdir(parents=True, exist_ok=True)
    cp = JOBS / f"{cfg.name}.json"
    cfg.to_json(cp)
    log = open(JOBS / f"{cfg.name}.log", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "kafc.sim", "--config", str(cp)], cwd=ROOT,
                            stdout=log, stderr=subprocess.STDOUT,
                            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    job_table()[cfg.name] = {"proc": proc, "start": time.time()}


def page_config():
    style.title("시뮬레이션 설정 · 엔진 실행", "구성 · 정책 · 인력 설정 후 1주 연속 실행", "F2 · F3")
    names = run_names()
    base_name = st.selectbox("불러올 구성", ["(B0 기준안)"] + names,
                             index=(names.index("FINAL_S2") + 1) if "FINAL_S2" in names else 0)
    base = SimConfig() if base_name == "(B0 기준안)" else SimConfig.from_json(RUNS / base_name / "config.json")

    with st.form("cfg"):
        c1, c2, c3, c4 = st.columns(4)
        scen = c1.selectbox("시나리오", ["S0", "S1", "S2", "G35"], index=["S0", "S1", "S2", "G35"].index(base.scenario),
                            help="S0 벤더값 / S1 PoC 성능 / S2 고장·잼·소모품·인력 / G35 S2 + 물량 35%")
        if "f2_run_name" not in st.session_state:   # 기본 이름은 한 번만 정한다(재실행마다 바뀌면 입력값이 초기화됨)
            st.session_state["f2_run_name"] = f"WEB_{time.strftime('%m%d_%H%M%S')}"
        name = c1.text_input("실행 이름", key="f2_run_name")
        robots = c2.number_input("구매 로봇 (대)", 50, 400, base.n_robots, 5)
        rented = c2.number_input("피크 임차 로봇 (대)", 0, 200, base.rented_robots, 2)
        wip = c3.number_input("스테이션당 WIP 상한", 2, 30, base.wip)
        seed = c3.number_input("난수 시드", 0, 10**9, base.seed)
        sd = c4.number_input("주간 인력 (명)", 0, 6, base.staff_day)
        sn = c4.number_input("야간 인력 (명)", 0, 6, base.staff_night)
        o1, o2, o3 = st.columns(3)
        spl = o1.checkbox("롤 스플라이서", base.splicer)
        grip = o2.checkbox("그리퍼 옵션", base.gripper)
        log = o3.checkbox("애니메이션 로그 저장 (F4)", True)

        st.markdown("**스테이션 슬롯 (P01~P20) — 비우면 미설치**")
        cols = st.columns(10)
        stations = {}
        for i in range(20):
            slot = f"P{i + 1:02d}"
            cur = base.stations.get(slot, "-")
            v = cols[i % 10].selectbox(slot, ["-", "S", "M", "L"], index=["-", "S", "M", "L"].index(cur), key=f"st_{slot}")
            if v != "-":
                stations[slot] = v
        chargers = st.multiselect("충전기 슬롯 (C01~C30)", [f"C{i:02d}" for i in range(1, 31)], base.chargers)

        st.markdown("**운영 정책 · what-if**")
        p1, p2, p3, p4, p5 = st.columns(5)
        pol = dict(base.policy)
        ph = p1.text_input("선제 교체 시각 (쉼표, 비우면 없음)", ",".join(map(str, pol.get("preempt_hours", []))))
        prf = p2.number_input("선제 교체: 롤 잔량 <", 0.0, 1.0, float(pol.get("preempt_roll_frac", 0.5)), 0.05)
        ppf = p3.number_input("선제 교체: 패드 사용 >", 0.0, 1.0, float(pol.get("preempt_pad_frac", 0.5)), 0.05)
        pfm = p4.number_input("[what-if] 파지 실패 배수", 0.5, 5.0, float(pol.get("p_fail_mult", 1.0)), 0.1)
        rcm = p5.number_input("[what-if] 롤 용량 배수", 0.3, 1.5, float(pol.get("roll_cap_mult", 1.0)), 0.05)
        submitted = st.form_submit_button("설정 확인 (CAPEX·OPEX 계산)")

    hours = [int(h) for h in ph.replace(" ", "").split(",") if h]
    policy = {k: v for k, v in pol.items() if k not in ("preempt_hours", "preempt_roll_frac", "preempt_pad_frac",
                                                         "p_fail_mult", "roll_cap_mult")}
    if hours:
        policy.update(preempt_hours=hours, preempt_roll_frac=prf, preempt_pad_frac=ppf)
    if pfm != 1.0:
        policy["p_fail_mult"] = pfm
    if rcm != 1.0:
        policy["roll_cap_mult"] = rcm
    cfg = SimConfig(name=name.strip(), scenario=scen, stations=stations, n_robots=int(robots),
                    rented_robots=int(rented), chargers=sorted(chargers), wip=int(wip), staff_day=int(sd),
                    staff_night=int(sn), splicer=spl, gripper=grip, seed=int(seed), g35=scen == "G35",
                    record_log=log, policy=policy)
    cx, ox = capex(cfg), opex(cfg)
    c = st.columns(4)
    c[0].metric("CAPEX", f"{cx['capex']}억", f"한도 {COST['phase1_limit']}억 " + ("이내" if cx["within_phase1_limit"] else "초과"),
                delta_color="normal" if cx["within_phase1_limit"] else "inverse")
    c[1].metric("OPEX (bag 제외)", f"{ox['opex']}억/년", help="bag 비용은 시뮬레이션 사용량으로 실행 후 계산")
    c[2].metric("스테이션 · 충전기", f"{len(stations)} · {len(chargers)}")
    c[3].metric("bag S/M/L", "/".join(str(sum(v == b for v in stations.values())) for b in "SML"))
    st.caption("CAPEX 내역: " + ", ".join(f"{k} {v}" for k, v in cx.items() if k not in ("capex", "within_phase1_limit")))

    errs = []
    if not stations:
        errs.append("스테이션 없음")
    if not chargers:
        errs.append("충전기 없음")
    if not cfg.name or any(ch in cfg.name for ch in r'\/:*?"<>|'):
        errs.append("실행 이름 오류")
    if (RUNS / cfg.name).exists():
        errs.append(f"'{cfg.name}' 실행 결과 이미 존재 — 이름 변경 필요")
    for e in errs:
        st.warning(e)
    if st.button("▶ 시뮬레이션 실행 (1주, 약 3~5분)", type="primary", disabled=bool(errs)):
        start_job(cfg)
        st.success(f"'{cfg.name}' 실행 시작 — 아래 실행 현황에서 진행 확인")
    with st.expander("설정 JSON"):
        st.code(json.dumps(cfg.__dict__, ensure_ascii=False, indent=2), language="json")

    st.subheader("F3 · 실행 현황")
    jobs = job_table()
    if not jobs:
        st.caption("이 서버에서 시작한 실행 없음")
    for nm, j in sorted(jobs.items(), key=lambda x: -x[1]["start"]):
        rc = j["proc"].poll()
        tail = (JOBS / f"{nm}.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
        state = "실행 중" if rc is None else ("완료" if rc == 0 else f"실패(코드 {rc})")
        st.write(f"**{nm}** — {state} · 경과 {int(time.time() - j['start'])} s")
        if tail:
            st.code("\n".join(tail))
    if any(j["proc"].poll() is None for j in jobs.values()):
        st.button("현황 새로고침")


# =========================================================================== F4
def page_anim():
    style.title("레이아웃 애니메이션", "랙 · 스테이션 배치 위 로봇 · 빈 이동", "F4")
    names = [n for n in run_names() if anim.has_log(RUNS / n)]
    if not names:
        st.info("애니메이션 로그가 있는 실행 없음 — F2에서 '애니메이션 로그 저장'을 켜고 실행")
        return
    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    run = c1.selectbox("실행", names, index=default_run(names))
    day = c2.selectbox("날짜", DAYS, index=2)
    hh = c3.time_input("시작 시각", value=pd.Timestamp("14:00").time(), step=600)
    dur = c4.selectbox("구간 길이", [300, 600, 1200, 1800], index=1, format_func=lambda s: f"{s // 60}분")
    t = (pd.Timestamp(f"2026/{day}") - T0).total_seconds() + hh.hour * 3600 + hh.minute * 60
    k = kpi(run)
    st.caption(f"{run} · 시나리오 {k['scenario']} · 스테이션 테두리 = 로봇팔 상태, 칸 색 = bag 크기, q = 대기 로봇 수. "
               "로봇 위치는 엔진 로그의 구간 시각을 ㄱ자 경로로 보간한 표시용 위치")
    with st.spinner("프레임 생성 중…"):
        fr = anim.build_frames(RUNS / run, t, float(dur), 2.0)
    components.html(anim.to_html(fr), height=680, scrolling=False)


# =========================================================================== F5
def page_kpi():
    style.title("KPI 대시보드", "정시출고율 · 처리량 · 백로그 · 가동률 · 정지 원인", "F5")
    names = run_names()
    run = st.selectbox("실행", names, index=default_run(names))
    k = kpi(run)
    d = k["days"]
    pw = k["peak_window_1111"]
    c = st.columns(7)
    c[0].metric("주간 정시출고율", f"{k['on_time_pct_week']}%")
    c[1].metric("11/11 정시출고율", fmt(d.get("11/11", {}).get("on_time_pct"), "%"))
    c[2].metric("11/11 W4", fmt(d.get("11/11", {}).get("W4_on_time_pct"), "%"))
    c[3].metric("11/11 최종 완료", fmt(d.get("11/11", {}).get("last_done")))
    c[4].metric("피크 실효 UPH", pw["station_effective_uph"])
    c[5].metric("CAPEX", f"{k['capex']['capex']}억")
    c[6].metric("OPEX", f"{k.get('opex', {}).get('opex', '—')}억/년")
    s2 = k.get("s2", {})
    if s2:
        c = st.columns(4)
        c[0].metric("예외 주문/일", s2.get("4-4_exceptions_per_day"))
        c[1].metric("인적 개입/일", s2.get("4-4_interventions_per_day"))
        c[2].metric("야간 개입/일", s2.get("night_interventions_per_day"))
        ns = s2.get("4-3_night_stop_station_hours", {})
        c[3].metric("야간 정지 (스테이션·시간)", round(sum(v or 0 for v in ns.values()), 1),
                    " · ".join(f"{a} {b}" for a, b in ns.items()), delta_color="off")

    st.subheader("일별 정시출고율 (웨이브별)")
    daily = csv(RUNS / run / "daily.csv")
    st.dataframe(daily, width="stretch", hide_index=True)

    h = csv(RUNS / run / "hourly.csv")
    h["시각"] = T0 + pd.to_timedelta(h["hour"], unit="h")
    a, b = st.columns(2)
    flow = h.melt("시각", ["inflow_units", "units_processed"], "구분", "units").replace(
        {"inflow_units": "유입 상품", "units_processed": "처리 상품"})
    a.markdown("**시간대별 유입 vs 처리 (units/h)**")
    a.altair_chart(alt.Chart(flow).mark_line().encode(x="시각:T", y="units:Q", color="구분:N", tooltip=["시각:T", "구분", "units"]),
                   width="stretch")
    b.markdown("**백로그 (미완료 주문)**")
    b.altair_chart(alt.Chart(h).mark_area(opacity=.6).encode(x="시각:T", y=alt.Y("backlog_orders:Q", title="주문"),
                                                             tooltip=["시각:T", "backlog_orders"]), width="stretch")
    a, b = st.columns(2)
    arm = h.melt("시각", [c for c in h.columns if c.startswith("arm_")], "상태", "%")
    arm["상태"] = arm["상태"].str.replace("arm_", "").str.replace("_pct", "")
    a.markdown("**로봇팔 상태 비율 (%)**")
    a.altair_chart(alt.Chart(arm).mark_area().encode(x="시각:T", y=alt.Y("%:Q", stack=True), color=alt.Color(
        "상태:N", sort=["가동", "공급대기", "bag대기", "정지"]), tooltip=["시각:T", "상태", "%"]), width="stretch")
    rb = h.melt("시각", [c for c in h.columns if c.startswith("robot_")], "상태", "%")
    rb["상태"] = rb["상태"].str.replace("robot_", "").str.replace("_pct", "")
    b.markdown("**로봇 상태 비율 (%)**")
    b.altair_chart(alt.Chart(rb).mark_area().encode(x="시각:T", y=alt.Y("%:Q", stack=True), color="상태:N",
                                                    tooltip=["시각:T", "상태", "%"]), width="stretch")
    a, b = st.columns(2)
    a.markdown("**충전기 가동률 (%) · 스테이션 평균 대기 로봇**")
    a.altair_chart(alt.Chart(h).mark_line().encode(x="시각:T", y="charger_util_pct:Q") +
                   alt.Chart(h).mark_line(color="#e15759").encode(x="시각:T", y="station_queue_avg:Q"),
                   width="stretch")
    b.markdown("**스테이션별 처리 실적**")
    b.dataframe(csv(RUNS / run / "stations.csv"), width="stretch", hide_index=True)

    stops = RUNS / run / "stops.csv"
    if stops.exists() and stops.stat().st_size > 10:
        s = csv(stops)
        if len(s):
            st.subheader("설비 정지 (원인 × 근무조, 스테이션·시간)")
            st.dataframe(s.pivot_table(index="cause", columns="shift", values="hours", aggfunc="sum", fill_value=0).round(1),
                         width="stretch")
    sj = RUNS / run / "staff_jobs.csv"
    if sj.exists() and sj.stat().st_size > 10:
        j = csv(sj)
        if len(j):
            st.subheader("인력 작업 (건수 · 평균 대기 분)")
            st.dataframe(j.groupby(["job", "shift"]).agg(건수=("kind", "size"), 평균대기분=("wait_min", "mean")).round(1),
                         width="stretch")


# =========================================================================== F6
def page_compare():
    style.title("시나리오 · 대안 비교", "실행 결과 나란히 비교 · CAPEX · OPEX 자동 계산", "F6")
    p = COMPARE / "all_rounds.csv"
    if not p.exists():
        st.info("비교표 없음 — python -m kafc.sim.batch 로 대안 실행")
        return
    df = csv(p).drop_duplicates("name", keep="last")
    # 웹에서 실행한 결과도 비교표에 추가
    from kafc.sim.batch import row_from_summary
    extra = []
    for n in run_names():
        if n not in set(df["name"]) and (RUNS / n / "config.json").exists():
            try:
                extra.append(row_from_summary(SimConfig.from_json(RUNS / n / "config.json"), "(웹/단독 실행)", kpi(n)))
            except Exception:  # noqa: BLE001
                pass
    if extra:
        df = pd.concat([df, pd.DataFrame(extra)], ignore_index=True)
    sc = st.multiselect("시나리오", sorted(df["scenario"].unique()), sorted(df["scenario"].unique()))
    v = df[df["scenario"].isin(sc)]
    cols = ["name", "desc", "scenario", "stations", "bag_S/M/L", "robots", "rented", "chargers", "wip", "staff_night",
            "splicer", "gripper", "capex", "opex", "on_time_week", "on_time_1111", "W4_1111", "last_done_1111",
            "late_orders", "exceptions_per_day", "night_interventions_per_day", "peak_uph"]
    st.dataframe(v[[c for c in cols if c in v.columns]], width="stretch", hide_index=True, height=360)

    st.subheader("CAPEX × 11/11 정시출고율 (점 크기 = 야간 개입)")
    ch = alt.Chart(v).mark_circle(opacity=.75).encode(
        x=alt.X("capex:Q", title="CAPEX (억)", scale=alt.Scale(zero=False)),
        y=alt.Y("on_time_1111:Q", title="11/11 정시출고율 (%)"),
        color="scenario:N", size=alt.Size("night_interventions_per_day:Q", legend=None),
        tooltip=["name", "desc", "capex", "opex", "on_time_1111", "W4_1111", "last_done_1111"])
    rule = alt.Chart(pd.DataFrame({"x": [COST["phase1_limit"]]})).mark_rule(color="red", strokeDash=[4, 4]).encode(x="x:Q")
    st.altair_chart(ch + rule, width="stretch")

    pick = st.multiselect("시간대별 백로그를 겹쳐 볼 실행", [n for n in v["name"] if (RUNS / n / "hourly.csv").exists()],
                          [n for n in ["B0_S2", "R4_wip10", "FINAL_S2"] if n in set(v["name"]) or (RUNS / n).exists()][:3])
    if pick:
        hs = []
        for n in pick:
            h = csv(RUNS / n / "hourly.csv")[["hour", "backlog_orders", "units_processed"]]
            h["실행"] = n
            hs.append(h)
        h = pd.concat(hs)
        h["시각"] = T0 + pd.to_timedelta(h["hour"], unit="h")
        st.altair_chart(alt.Chart(h).mark_line().encode(x="시각:T", y=alt.Y("backlog_orders:Q", title="백로그(주문)"),
                                                        color="실행:N", tooltip=["실행", "시각:T", "backlog_orders"]),
                        width="stretch")
        rows = []
        for n in pick:
            kk = kpi(n)
            for dd in DAYS:
                if dd in kk["days"]:
                    rows.append({"실행": n, "날짜": dd, "정시출고율": kk["days"][dd]["on_time_pct"]})
        st.altair_chart(alt.Chart(pd.DataFrame(rows)).mark_bar().encode(
            x="날짜:N", xOffset="실행:N", y=alt.Y("정시출고율:Q", scale=alt.Scale(domain=[0, 100])), color="실행:N",
            tooltip=["실행", "날짜", "정시출고율"]), width="stretch")


# =========================================================================== F7
def diagnose(k: dict) -> list[str]:
    """피크 구간 KPI로 병목을 규칙 기반 판정."""
    pw = k["peak_window_1111"]
    arm, rb = pw["arm_pct"], pw["robot_pct"]
    q = pw["station_queue_avg"]
    out = []
    if arm.get("공급대기", 0) >= 15 and rb.get("유휴", 0) >= 20:
        out.append(f"**빈 공급 정책 병목** — 로봇팔 공급대기 {arm['공급대기']}%인데 로봇 유휴 {rb['유휴']}%: "
                   "로봇 여유에도 스테이션 빈 공급 지연 → WIP 상한·배정 규칙 점검")
    elif arm.get("공급대기", 0) >= 15:
        out.append(f"**로봇 부족** — 로봇팔 공급대기 {arm['공급대기']}%, 로봇 유휴 {rb.get('유휴', 0)}%")
    if arm.get("가동", 0) >= 85:
        out.append(f"**로봇팔 능력 한계** — 피크 가동률 {arm['가동']}% → 스테이션 증설 또는 파지 성능 개선")
    if arm.get("정지", 0) >= 5:
        out.append(f"**설비 정지** — 피크 로봇팔 정지 {arm['정지']}% (롤·잼·고장)")
    if q:
        mx = max(q, key=q.get)
        avg = sum(q.values()) / len(q)
        if q[mx] >= 2 * avg and q[mx] >= 1.5:
            out.append(f"**스테이션 불균형** — {mx} 대기 {q[mx]}대 (평균 {avg:.2f}) → bag 배분 재조정")
    if pw.get("charger_util_pct", 0) >= 80:
        out.append(f"**충전기 포화** — 가동률 {pw['charger_util_pct']}%")
    if rb.get("충전", 0) >= 15:
        out.append(f"**충전 쏠림** — 피크 로봇 {rb['충전']}%가 충전 중")
    ns = k.get("s2", {}).get("4-3_night_stop_station_hours", {})
    tot = sum(v or 0 for v in ns.values())
    if tot >= 20:
        top = max(ns, key=lambda x: ns[x] or 0)
        out.append(f"**야간 무인 정지** — 주간 합계 {tot:.1f} 스테이션·시간, 최대 원인 '{top}' {ns[top]} → 야간 인력·스플라이서·선제 교체")
    if not out:
        out.append("뚜렷한 병목 없음 — 피크에서도 로봇팔 가동·공급이 균형")
    return out


def page_report():
    style.title("병목 · 리스크 보고서", "병목 진단 · 리스크 Top 5 · 투자 권고 · 답안표", "F7")
    names = run_names()
    run = st.selectbox("병목 진단할 실행", names, index=default_run(names))
    k = kpi(run)
    pw = k["peak_window_1111"]
    st.subheader(f"병목 진단 — {run} (피크 {pw['window']})")
    for line in diagnose(k):
        st.markdown("- " + line)
    a, b, c = st.columns(3)
    a.markdown("**로봇팔 (%)**")
    a.dataframe(pd.Series(pw["arm_pct"], name="%"), width="stretch")
    b.markdown("**로봇 (%)**")
    b.dataframe(pd.Series(pw["robot_pct"], name="%"), width="stretch")
    q = pd.DataFrame({"대기 로봇": pw["station_queue_avg"]})
    c.markdown(f"**스테이션 평균 대기 · 충전기 {pw['charger_util_pct']}%**")
    c.dataframe(q, width="stretch")

    t1, t2, t3 = st.tabs(["리스크 Top 5", "투자 권고", "부록 C 답안표"])
    for tab, p in [(t1, COMPARE / "risk_register.md"), (t2, REPORT / "decision.md"), (t3, REPORT / "answer_sheet.md")]:
        with tab:
            if p.exists():
                txt = p.read_text(encoding="utf-8")
                st.markdown(txt)
                st.download_button(f"{p.name} 내려받기", txt, file_name=p.name, key=f"dl_{p.name}")
            else:
                st.info(f"{p.relative_to(ROOT)} 없음 — python -m kafc.sim.risk / python -m kafc.sim.decision 실행")
    if st.button("리스크 레지스터·권고·답안표 다시 생성 (최신 실행 결과 반영)"):
        with st.spinner("생성 중…"):
            for m in ("kafc.sim.risk", "kafc.sim.decision"):
                r = subprocess.run([sys.executable, "-m", m], cwd=ROOT, capture_output=True, text=True,
                                   encoding="utf-8", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
                if r.returncode:
                    st.error(r.stderr[-2000:])
        st.rerun()


# =========================================================================== 라우팅
from webapp import home_page, style  # noqa: E402
from webapp.center_page import MENU, MENU_NAME, page_center  # noqa: E402
from webapp.invest_page import page_invest  # noqa: E402

HOME = st.Page(home_page.page_home, title="홈", url_path="home", default=True)
PLANT = st.Page(page_center, title="3D 시뮬레이션·스카다", url_path="plant")
PAGES = [
    HOME,
    PLANT,
    st.Page(page_data, title="F1 데이터", url_path="f1"),
    st.Page(page_config, title="F2·F3 설정·실행", url_path="f2"),
    st.Page(page_anim, title="F4 애니메이션", url_path="f4"),
    st.Page(page_kpi, title="F5 KPI", url_path="f5"),
    st.Page(page_compare, title="F6 비교", url_path="f6"),
    st.Page(page_report, title="F7 보고서", url_path="f7"),
    st.Page(page_invest, title="투자 판단 기준", url_path="invest"),
]
home_page.PAGES.update({p.url_path: p for p in PAGES})
nav = st.navigation(PAGES, position="hidden")
style.apply()


def _go_home():
    st.session_state.goto = "home"


def _go_zone(k: str):
    st.session_state.zone_focus = k          # 페이지 이동에도 유지되는 일반 상태값
    st.session_state.goto = "plant"


st.session_state.setdefault("zone_focus", "all")
style.sidebar(MENU, MENU_NAME, st.session_state.zone_focus, _go_home, _go_zone, home_active=nav.title != PLANT.title)
goto = st.session_state.pop("goto", None)
if goto == "home" and nav.title != HOME.title:
    st.switch_page(HOME)
if goto == "plant" and nav.title != PLANT.title:
    st.switch_page(PLANT)
style.header(PAGES[1:], nav.title, {"3D 시뮬레이션·스카다": "3D 시뮬레이션", "F2·F3 설정·실행": "F2·F3 실행", "투자 판단 기준": "투자 판단"})
if nav.title not in (PLANT.title, HOME.title):
    st.sidebar.caption(f"실행 결과 {len(run_names())}건 · out/runs")
nav.run()
