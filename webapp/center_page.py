"""센터 전체·영역별 3D/스카다 시뮬레이션 화면 (빠른 모델)."""
from __future__ import annotations

import json
import time

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from kafc.fc.catalog import (CAGE_MOVERS, TYPES, ZONE_NAMES, ZONES, CenterCfg, ZoneCfg, capex_center,
                             default_center, staff_cost)
from kafc.fc.improve import (KNOBS, UTIL_NAME, add_unit, auto_fix, auto_fix_trial, hourly_util, size_to_util, try_each,
                             zone_delay)
from kafc.fc.model import THR_KEYS
from kafc.fc.model import bottlenecks, clock, simulate, ts
from kafc.config import ROOT
from webapp import plant3d

SAVE = ROOT / "out" / "fc" / "configs"
ZL = {**ZONE_NAMES, "na_line": "④'' 예외 처리 — 수작업 폴리백(자동화 불가 주문)", "pack_desk": "④' 포장대(검수·박스, 이전 흐름)",
      "cage_mover": "⑤' 랩핑", "chargers": "③' 충전기", "depal": "②' 디팔레타이저"}


def _cfg() -> CenterCfg:
    if "fc_cfg" not in st.session_state:
        st.session_state.fc_cfg = default_center().to_dict()
    return CenterCfg.from_dict(st.session_state.fc_cfg)


def _set(cfg: CenterCfg):
    st.session_state.fc_cfg = cfg.to_dict()
    st.session_state.cfg_ver = st.session_state.get("cfg_ver", 0) + 1
    for k in [k for k in st.session_state if k.startswith(("fcw_", "fcs"))]:
        del st.session_state[k]        # 위젯 값을 새 설정으로 다시 읽게 함


def _win(cfg: CenterCfg) -> str:
    return st.session_state.get("fc_win") or f"{cfg.report_day} 14:00"


WARM = 900


def _run(cfg: CenterCfg):
    t = time.time()
    w0 = ts(_win(cfg)); dur = int(st.session_state.get("fc_dur", 30)) * 60
    sim, r = simulate(cfg, trace=(w0 - WARM, w0 + dur))   # 앞 15분은 컨베이어 축적 워밍업용
    st.session_state.fc_res = {"res": r, "plant": plant3d.payload(sim, cfg, warm=WARM), "cfg": cfg.to_dict(), "win": _win(cfg), "dur": int(st.session_state.get("fc_dur", 30)),
                               "elapsed": round(time.time() - t, 1), "capex": capex_center(cfg), "staff": staff_cost(cfg)}


# =========================================================================== 좌측 공정 메뉴
MENU = ["all"] + ZONES
MENU_NAME = {"all": "센터 전체", **ZONE_NAMES}
ZONE_KNOBS = {"inbound": ["inbound"], "decant": ["depal", "decant"], "storage": ["storage", "chargers"],
              "packing": ["packing", "pack_desk", "na_line"], "sortation": ["sortation", "pal_peak", "cage_mover"], "shipping": ["shipping"]}
ZONE_WAIT_KEYS = {"inbound": ["inbound"], "decant": ["decant"], "storage": ["storage"],
                  "packing": ["packing", "pack_desk", "na_line"], "sortation": ["sortation"], "shipping": ["shipping"]}


def focus() -> str:
    return st.session_state.get("zone_focus", "all")


def _knob_val(cfg: CenterCfg, kb: str) -> int:
    v = {"chargers": cfg.chargers, "na_line": cfg.na_stations, "cage_mover": cfg.cage_movers,
         "pack_desk": cfg.pack_desks, "depal": cfg.depal_lines, "pal_peak": cfg.pal_peak}.get(kb)
    return cfg.zone(kb).units if v is None else v


def _bump(cfg: CenterCfg, kb: str, n: int):
    new = add_unit(cfg, kb, n)
    _set(new)
    with st.spinner(f"{KNOBS[kb]} {'+' if n > 0 else '−'}1 → 재실행 중…"):
        _run(new)
    st.rerun()


def knob_row(cfg: CenterCfg, kb: str, box, key: str):
    a, b, c = box.columns([2.6, 1, 1])
    a.markdown(f"<div style='font-size:13px;padding-top:6px'>{KNOBS[kb]} <b>{_knob_val(cfg, kb)}</b></div>",
               unsafe_allow_html=True)
    if b.button("−", key=f"{key}_m_{kb}"):
        _bump(cfg, kb, -1)
    if c.button("＋", key=f"{key}_p_{kb}"):
        _bump(cfg, kb, 1)


def zone_controls(cfg: CenterCfg, z: str) -> CenterCfg:
    """선택한 공정 영역의 설비 유형·대수·인원 (좌측 사이드바)."""
    sb = st.sidebar
    K = lambda n: f"fcs{st.session_state.get('cfg_ver', 0)}_{n}"   # 구성 변경 시 위젯 초기화
    zc = cfg.zone(z)
    opts = [k for k, v in TYPES[z].items() if not v.get("legacy")] or list(TYPES[z])
    if zc.type not in opts:
        opts = [zc.type] + opts
    typ = sb.selectbox("설비 유형", opts, index=opts.index(zc.type), key=K(f"{z}_type"),
                       format_func=lambda o: f"{TYPES[z][o]['name']} [{TYPES[z][o]['src']}]")
    t = TYPES[z][typ]
    units = sb.number_input("대수", 0, 2000, zc.units, 1, key=K(f"{z}_units"))
    a, b = sb.columns(2)
    sd = a.number_input("주간 인원", 0.0, 500.0, float(zc.staff_day), 1.0, key=K(f"{z}_sd"), disabled=t.get("staff", 0) == 0)
    sn = b.number_input("야간 인원", 0.0, 500.0, float(zc.staff_night), 1.0, key=K(f"{z}_sn"), disabled=t.get("staff", 0) == 0)
    _pn = {"tote_s": "토트 1개 적층 {}초", "chute_s": "폴리백 슈트 투하 {}초", "box_s": "1개 적재 {}초", "rate": "시간당 {}",
           "staff": "인원 {}명", "capex": "{}억원", "bag": None, "legacy": None, "model": None}
    sb.caption("대당 " + ", ".join((_pn[k].format(v) if k in _pn else f"{k} {v}") for k, v in t.items()
                                  if k not in ("name", "src") and _pn.get(k, "") is not None))
    cfg.zones[z] = ZoneCfg(typ, int(units), sd, sn)
    if z == "storage":
        cfg.chargers = sb.number_input("충전기 (기)", 0, 200, cfg.chargers, 1, key=K(f"ch"))
        cfg.putaway_priority = sb.selectbox("입고 적치 우선순위", ["low", "high"], index=["low", "high"].index(cfg.putaway_priority),
                                            key=K(f"pp"), format_func=lambda v: {"low": "출고 우선", "high": "적치 우선"}[v])
    if z == "packing" and t.get("bag"):
        n = int(units)
        bags = sb.text_input("셀별 폴리백 크기 (S/M/L 순서)", (cfg.station_bags * 10)[:n], key=K("bags"),
                             help="셀마다 오토배거에 거는 폴리백 롤 크기. 주문은 bag 크기가 맞는 셀로 배정")
        cfg.station_bags = "".join(ch for ch in bags.upper() if ch in "SML") or cfg.station_bags
        cfg.wip = sb.number_input("셀당 동시 주문 (WIP)", 1, 30, cfg.wip, 1, key=K("wip"),
                                  help="셀에 배정해 둘 수 있는 주문 상한 — 클수록 AGV가 셀 앞에 많이 대기")
        cfg.gripper = sb.checkbox("그리퍼 옵션 (피킹 로봇)", cfg.gripper, key=K("grip"))
    if z == "packing" and not t.get("bag"):
        cfg.red_totes = sb.number_input("순환 레드 토트 (개)", 10, 3000, cfg.red_totes, 10, key=K("red"),
                                        help="동시에 피킹 중인 주문 상한(주문별 합포장 토트)")
        cfg.gripper = sb.checkbox("그리퍼 옵션 (피킹 로봇)", cfg.gripper, key=K("grip"))
        sb.markdown("**④' 포장대 — 작업자 검수·박스 포장** [가정]")
        a, b, c = sb.columns(3)
        cfg.pack_desks = a.number_input("포장대", 0, 500, cfg.pack_desks, key=K("pd"))
        cfg.pack_staff_day = b.number_input("주간", 0, 500, cfg.pack_staff_day, key=K("pdd"))
        cfg.pack_staff_night = c.number_input("야간", 0, 500, cfg.pack_staff_night, key=K("pdn"))
        a, b = sb.columns(2)
        cfg.pack_order_s = a.number_input("주문당 (초)", 5.0, 300.0, cfg.pack_order_s, 5.0, key=K("pdo"))
        cfg.pack_unit_s = b.number_input("상품당 (초)", 0.0, 60.0, cfg.pack_unit_s, 0.5, key=K("pdu"))
    if z == "packing":
        sb.markdown("**④'' 예외 처리 — 자동화 불가 주문 수작업 폴리백 라인** [가정]")
        cfg.na_line = sb.checkbox("사용", cfg.na_line, key=K("na"))
        a, b, c = sb.columns(3)
        cfg.na_stations = a.number_input("포장대", 0, 500, cfg.na_stations, key=K("nas"))
        cfg.na_staff_day = b.number_input("주간", 0, 500, cfg.na_staff_day, key=K("nad"))
        cfg.na_staff_night = c.number_input("야간", 0, 500, cfg.na_staff_night, key=K("nan"))
    if z == "sortation":
        mv = [k for k, v in CAGE_MOVERS.items() if not v.get("legacy")]
        if cfg.cage_mover not in mv:
            mv = [cfg.cage_mover] + mv
        cfg.cage_mover = sb.selectbox("팔레트 마감 처리", mv, index=mv.index(cfg.cage_mover), key=K("mv"),
                                      format_func=lambda o: CAGE_MOVERS[o]["name"])
        a, b, c = sb.columns(3)
        cfg.cage_movers = a.number_input("랩핑기", 0, 50, cfg.cage_movers, key=K("mvn"))
        if "tote_s" in TYPES["sortation"][cfg.zone("sortation").type]:
            sb.markdown("**권역 출고 토트** — 폴리백은 토트에 적입, 로봇은 토트를 팔레트에 적층 [가정]")
            a, b, c = sb.columns(3)
            cfg.tote_capacity = float(a.number_input("토트당 폴리백", 2.0, 40.0, float(cfg.tote_capacity), 1.0, key=K("tc"), help="S 환산(M 1.5, L 2.5)"))
            cfg.totes_per_pallet = b.number_input("팔레트당 토트", 4, 40, cfg.totes_per_pallet, 4, key=K("tpp"), help="층당 4 × 단수")
            cfg.routes = c.number_input("권역 수", 1, 60, cfg.routes, key=K("rt"), help="로봇 1대가 권역 ÷ 로봇 수 만큼 팔레트 담당")
        else:
            sb.markdown("**피크 시간대 증설** — 셀마다 2번째 로봇 + 투입 컨베이어·스테이션")
            a, b, c = sb.columns(3)
            cfg.pal_peak = a.number_input("모듈 수", 0, cfg.zone("sortation").units, min(cfg.pal_peak, cfg.zone("sortation").units), key=K("ppk"))
            h0 = b.number_input("시작(시)", 0, 23, int(cfg.pal_peak_hours[0]), key=K("pph0"))
            h1 = c.number_input("끝(시)", 0, 24, int(cfg.pal_peak_hours[1]), key=K("pph1"))
            cfg.pal_peak_hours = (h0, h1)
            cfg.cage_capacity = b.number_input("팔레트당 폴리백", 10, 300, cfg.cage_capacity, key=K("cc"), help="S 환산(M 1.5, L 2.5)")
            cfg.routes = c.number_input("권역 수", 1, 60, cfg.routes, key=K("rt"))
    if z == "shipping":
        a, b = sb.columns(2)
        cfg.depart_offset_min = a.number_input("출차=마감+(분)", 0.0, 240.0, cfg.depart_offset_min, 15.0, key=K(f"dep"))
        cfg.dock_open_min = b.number_input("상차 가능(분 전)", 15.0, 600.0, cfg.dock_open_min, 15.0, key=K(f"dock"))
    if z == "inbound":
        cfg.inbound_factor = sb.number_input("일 입고량 (일평균 출고 대비)", 0.0, 3.0, cfg.inbound_factor, 0.1, key=K(f"if"))
        a, b, c = sb.columns(3)
        h0 = a.number_input("도착 시작", 0, 23, cfg.inbound_hours[0], key=K(f"h0"))
        h1 = b.number_input("도착 종료", 1, 24, cfg.inbound_hours[1], key=K(f"h1"))
        cfg.inbound_hours = (int(h0), int(max(h1, h0 + 1)))
        cfg.cases_per_pallet = c.number_input("팔레트당 케이스", 1, 200, cfg.cases_per_pallet, key=K(f"cpp"))
    if z == "decant":
        a, b = sb.columns(2)
        cfg.depal_lines = a.number_input("디팔레타이저 (라인)", 1, 8, cfg.depal_lines, key=K("dl"))
        cfg.depal_case_s = b.number_input("케이스당 (초)", 2.0, 60.0, cfg.depal_case_s, 0.5, key=K("dcs"))
        a, b = sb.columns(2)
        cfg.units_per_case = a.number_input("케이스당 상품", 1, 200, cfg.units_per_case, key=K(f"upc"))
        cfg.units_per_bin = b.number_input("빈 채움 상품", 1, 500, cfg.units_per_bin, key=K(f"upb"))
    return cfg


def assumptions_panel(cfg: CenterCfg) -> CenterCfg:
    a, b, c, d = st.columns(4)
    cfg.start = a.text_input("시작 (MM/DD HH:MM)", cfg.start, key="fcw_start", help="웜업 포함. 기본 11/10 12:00")
    cfg.end = b.text_input("종료", cfg.end, key="fcw_end")
    days = ["11/09", "11/10", "11/11", "11/12", "11/13", "11/14"]
    cfg.report_day = c.selectbox("평가 접수일", days, index=days.index(cfg.report_day), key="fcw_rd")
    cfg.seed = d.number_input("난수 시드", 0, 10**9, cfg.seed, key="fcw_seed")
    a, b = st.columns(2)
    cfg.p_fail_mult = a.number_input("[what-if] 파지 실패 배수", 0.5, 5.0, cfg.p_fail_mult, 0.1, key="fcw_pf")
    cfg.calib_mult = b.number_input("포장 시간 보정 계수 (정밀 엔진 대비)", 0.8, 1.3, cfg.calib_mult, 0.01, key="fcw_cm",
                                    help="out/fc/calibration.csv 기준 1.05")
    st.caption("[데이터] 주문 접수 시각·상품 수·bag·자동화 여부, 로봇 이동시간 분포(정밀 엔진), 로봇팔 PoC 성능. "
               "[가정] 입고·소분·분류·출고·수작업 라인의 설비 성능·인원·출차 시각.")
    return cfg


# =========================================================================== 페이지
def page_center():
    cfg = _cfg()
    z = focus()
    sb = st.sidebar
    sb.divider()
    if z == "all":
        sb.markdown("**설비 빠른 조작** — ±1 후 즉시 재실행")
        _bag = TYPES["packing"][cfg.zone("packing").type].get("bag")
        for kb in KNOBS:
            _tote = "tote_s" in TYPES["sortation"][cfg.zone("sortation").type]
            if not (_bag and kb == "pack_desk") and not (_tote and kb == "pal_peak"):   # 폴리백 셀: 포장대 없음 · 토트 흐름: 피크 모듈 없음
                knob_row(cfg, kb, sb, "all")
    else:
        sb.markdown(f"**{ZONE_NAMES[z]} 설비 구성**")
        cfg = zone_controls(cfg, z)
        sb.markdown("**±1 후 즉시 재실행**")
        for kb in ZONE_KNOBS[z]:
            if not (TYPES["packing"][cfg.zone("packing").type].get("bag") and kb == "pack_desk") and \
                    not ("tote_s" in TYPES["sortation"][cfg.zone("sortation").type] and kb == "pal_peak"):
                knob_row(cfg, kb, sb, z)
    st.session_state.fc_cfg = cfg.to_dict()
    cx = capex_center(cfg)
    sb.divider()
    if sb.button("▶ 시뮬레이션 실행", type="primary", width="stretch"):
        with st.spinner("시뮬레이션 중… (약 15~20초)"):
            _run(cfg)
    if sb.button("기본 구성으로", width="stretch"):
        _set(default_center())
        st.rerun()
    sb.metric("CAPEX — R11 범위 (보관·포장)", f"{cx['r11_scope']}억", "한도 470억 " + ("이내" if cx["r11_scope"] <= 470 else "초과"),
              delta_color="normal" if cx["r11_scope"] <= 470 else "inverse")
    sb.metric("CAPEX — 센터 전체 [가정 포함]", f"{cx['total']}억", f"현장 인건비 {staff_cost(cfg)}억/년", delta_color="off")

    from webapp import style
    style.title(MENU_NAME[z], "정밀 3D 시뮬레이션 · 3D 스카다 — 왼쪽 설비 대수를 바꾸면 즉시 다시 실행", "3D SCADA")
    if "fc_res" not in st.session_state:
        with st.spinner("최초 시뮬레이션 중… (약 15~20초)"):
            _run(cfg)
    R = st.session_state.fc_res
    r = R["res"]
    if R["cfg"] != cfg.to_dict():
        st.warning("설정 변경됨 — 화면은 이전 구성 결과. 좌측 ▶ 시뮬레이션 실행으로 갱신")

    m = st.columns([1, 1.3, 1, 0.8, 0.8, 1, 1.6, 0.9])
    m[0].metric("포장 정시율", f"{r['pack_on_time_pct']}%")
    m[1].metric("출고 정시율", f"{r['ship_on_time_pct_all']}%", f"자동 {r['ship_on_time_pct_auto']} · 수작업 {r['ship_on_time_pct_na']}",
                delta_color="off")
    m[2].metric("최종 bag", (r["last_bag"] or "—")[6:] or "—")
    m[3].metric("미완료", r["unfinished"])
    m[4].metric("예외", r["exceptions"])
    m[5].metric("적치 대기", f"{r['putaway_wait_min_avg']}분")
    hours = [f"{r['report_day']} {h:02d}:00" for h in range(0, 24)] + [f"{r['report_day'][:3]}{int(r['report_day'][3:]) + 1:02d} {h:02d}:00" for h in range(0, 8)]
    win = m[6].selectbox("3D 재생 시작", hours, index=hours.index(R["win"]) if R["win"] in hours else 14,
                         help="선택한 시각부터 모든 로봇·로봇팔·폴리백·트럭의 이벤트를 기록해 재생. 피킹 대기 물량이 쌓였다 풀리는 시간대를 보려면 길게")
    durs = [30, 60, 120]
    dur = m[7].selectbox("길이(분)", durs, index=durs.index(R.get("dur", 30)) if R.get("dur", 30) in durs else 0,
                         help="길수록 기록·전송이 무거워집니다(30분 ≈ 2 MB)")
    if win != R["win"] or dur != R.get("dur", 30):
        st.session_state.fc_win = win; st.session_state.fc_dur = dur
        with st.spinner(f"{win} 구간 궤적 기록 중…"):
            _run(CenterCfg.from_dict(R["cfg"]))
        st.rerun()

    data = dict(R["plant"], focus=z)
    _pk = CenterCfg.from_dict(R["cfg"]).zone("packing").type
    if data.get("flow") != "tote" and TYPES["packing"][_pk].get("legacy"):
        st.info("경진대회 기준 흐름(폴리배거·소터) 유형 선택 상태 — 3D 상세 장면은 상세 운영 시나리오 유형에서 표시 "
                "— 좌측 '기본 구성으로' 선택")
    else:
        components.html(plant3d.to_html(data), height=800)
    st.caption("마우스: 좌클릭 회전 · 우클릭 이동 · 휠 확대 · 개체 클릭 시 상세. 3D는 빠른 모델의 개체별 이벤트 기록을 그대로 재생: "
               "트럭 도착 → AMR 하역 → 디팔레타이징 → 소분 셀(디캡·피스피킹) → AGV 블루 토트 적치 → 포장 셀(피스피킹 로봇 → 오토배거 폴리백, 무인) "
               "→ 폴리백 출고 컨베이어 → 팔레타이징 → 랩핑 → AMR 상차 → 출차.")

    tabs = st.tabs(["물동량·설비 구성", "가동률 80% 설비 산정", "병목 — 언제 어디서", "설비별 +1 효과", "병목 자동 해소",
                    "가정값·시뮬레이션 창", "CAPEX"])
    with tabs[0]:
        flow_view(CenterCfg.from_dict(R["cfg"]), r)
    with tabs[1]:
        sizing_view(cfg)
    with tabs[2]:
        bottleneck_view(r, z)
    with tabs[3]:
        st.caption("각 설비를 1대 추가했을 때 지연 주문 감소량 (병렬 시험)")
        if st.button(f"{len(KNOBS)}개 설비 +1 동시 시험 (병렬, 약 40~60초)"):
            with st.spinner("시험 중…"):
                st.session_state.fc_try = try_each(cfg)
        if "fc_try" in st.session_state:
            tr = st.session_state.fc_try
            st.caption(f"현재 지연 주문 {tr.attrs.get('base_late', '?')}건 기준")
            st.dataframe(tr.drop(columns=["knob"]), hide_index=True, width="stretch")
    with tabs[4]:
        autofix_view(cfg)
    with tabs[5]:
        cfg = assumptions_panel(cfg)
        st.session_state.fc_cfg = cfg.to_dict()
        SAVE.mkdir(parents=True, exist_ok=True)
        names = sorted(p.stem for p in SAVE.glob("*.json"))
        a, b = st.columns(2)
        nm = a.text_input("구성 이름", cfg.name)
        if a.button("구성 저장"):
            cfg.name = nm
            (SAVE / f"{nm}.json").write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            st.success("저장됨")
        if names:
            pick = b.selectbox("불러오기", names)
            if b.button("불러오기"):
                _set(CenterCfg.from_dict(json.loads((SAVE / f"{pick}.json").read_text(encoding="utf-8"))))
                st.rerun()
    with tabs[6]:
        st.dataframe(pd.DataFrame({"영역": [ZONE_NAMES.get(k, k) for k in cx], "CAPEX (억원)": list(cx.values())}), hide_index=True)


# 공정 → (처리량 키, 가동률 키)
PROC = [("inbound", "inbound"), ("depal", "depal"), ("decant", "decant"), ("storage", "storage"), ("picking", "packing"),
        ("pack_desk", "pack_desk"), ("na_line", "na"), ("sortation", "chute"), ("palletize", "sortation"), ("cage_mover", "mover"), ("shipping", "shipping")]


def equipment_rows(cfg: CenterCfg) -> list[dict]:
    """공정별 설비 구성(대수)."""
    zn = lambda k: TYPES[k][cfg.zone(k).type]["name"]
    u = lambda k: cfg.zone(k).units
    pk = f" + 피크 모듈 {cfg.pal_peak} ({cfg.pal_peak_hours[0]:02d}–{cfg.pal_peak_hours[1]:02d}시)" if cfg.pal_peak else ""
    return [
        {"공정": "① 입고", "설비": f"입고 도크 {cfg.in_docks} · {zn('inbound')} {u('inbound')}"},
        {"공정": "② 입고 처리", "설비": f"디팔레타이저 {cfg.depal_lines}라인 · {zn('decant')} {u('decant')}"},
        {"공정": "③ 보관", "설비": f"{zn('storage')} {u('storage')}대 · 충전기 {cfg.chargers}"},
        *([{"공정": "④ 포장", "설비": f"{zn('packing')} {u('packing')} (폴리백 {(cfg.station_bags * 10)[:u('packing')]}) · 셀당 WIP {cfg.wip}"}]
          if TYPES["packing"][cfg.zone("packing").type].get("bag") else
          [{"공정": "④ 피킹", "설비": f"{zn('packing')} {u('packing')} (bag {cfg.station_bags}) · 레드 토트 {cfg.red_totes}"},
           {"공정": "④' 포장대", "설비": f"포장대 {cfg.pack_desks} · 작업자 주간 {cfg.pack_staff_day} / 야간 {cfg.pack_staff_night}"}]),
        {"공정": "④'' 예외 처리", "설비": f"자동화 불가 주문 수작업 폴리백대 {cfg.na_stations if cfg.na_line else 0} · 작업자 주간 {cfg.na_staff_day} / 야간 {cfg.na_staff_night}"},
        ({"공정": "⑤ 출고 처리", "설비": f"폴리백 소터 → 권역 출고 토트 {cfg.routes} (토트당 S {cfg.tote_capacity:g}) → 토트 팔레타이저 {u('sortation')}대"
                                       f"(1대당 팔레트 {round(cfg.routes / max(u('sortation'), 1))}, 팔레트당 토트 {cfg.totes_per_pallet}) · {CAGE_MOVERS[cfg.cage_mover]['name']} {cfg.cage_movers}"}
         if "tote_s" in TYPES["sortation"][cfg.zone("sortation").type] else
         {"공정": "⑤ 출고 처리", "설비": f"{zn('sortation')} {u('sortation')}셀{pk} · {CAGE_MOVERS[cfg.cage_mover]['name']} {cfg.cage_movers}"}),
        {"공정": "⑥ 출고", "설비": f"출고 도크 {cfg.out_docks} · {zn('shipping')} {u('shipping')}"},
    ]


def flow_view(cfg: CenterCfg, r: dict):
    """공정별 시간당 물동량 · 시간대별 가동률 · 설비 구성."""
    d0 = int(ts(f"{r['report_day']} 00:00") // 3600)
    th = r.get("throughput")
    hu = hourly_util(r)
    st.markdown("**설비 구성**")
    st.dataframe(pd.DataFrame(equipment_rows(cfg)), hide_index=True, width="stretch")
    if th is None or th.empty:
        st.info("처리량 기록 없음 — 좌측 ▶ 시뮬레이션 실행")
        return
    th = th[(th["hour"] >= d0) & (th["hour"] < d0 + 24)]
    rows = []
    for pk, uk in PROC:
        x = th[th["proc"] == pk]
        if x.empty:
            continue
        name, unit = THR_KEYS[pk]
        top = x.loc[x["n"].idxmax()]
        uu = hu[uk] if uk in hu else None
        rows.append({"공정": name, "단위": unit, "평가일 처리량": int(x["n"].sum()), "시간당 평균": round(x["n"].sum() / 24),
                     "시간당 최대": int(top["n"]), "최대 시각": clock(top["hour"] * 3600)[6:],
                     "최대 가동률 %": round(float(uu.max()), 1) if uu is not None else None,
                     "80% 초과 시간": int((uu > 80.05).sum()) if uu is not None else None})
    st.markdown(f"**공정별 시간당 물동량 — {r['report_day']} (0–24시)** · 가동률은 시간대 평균, 목표 80% 이하")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    th = th.copy()
    th["공정"] = th["proc"].map(lambda k: f"{THR_KEYS[k][0]} ({THR_KEYS[k][1]})")
    th["시"] = (th["hour"] - d0).astype(int)
    st.altair_chart(alt.Chart(th).mark_bar().encode(
        x=alt.X("시:O", title="시각"), y=alt.Y("n:Q", title="시간당 처리"),
        tooltip=["공정", "시", "n"]).properties(width=230, height=110).facet(facet="공정:N", columns=4)
        .resolve_scale(y="independent"))
    if len(hu):
        u = hu.reset_index().melt(id_vars="t", var_name="k", value_name="u")
        u["자원"] = u["k"].map(lambda k: UTIL_NAME.get(k, k))
        u["시"] = u["t"].map(lambda h: clock(h * 3600)[6:])
        st.markdown("**시간대별 평균 가동률 (%)** — 80% 넘는 칸이 병목 위험")
        st.altair_chart(alt.Chart(u).mark_rect().encode(
            x=alt.X("시:O", sort=None, axis=alt.Axis(labelAngle=-60)), y=alt.Y("자원:N"),
            color=alt.Color("u:Q", title="가동률 %", scale=alt.Scale(domain=[0, 80, 100], range=["#e0f2fe", "#fde68a", "#dc2626"])),
            tooltip=["자원", "시", alt.Tooltip("u:Q", format=".1f")]), width="stretch")


def sizing_view(cfg: CenterCfg):
    st.caption("가동률 100%는 대기열이 끝없이 길어지는 지점. 평가일 시간대별 평균 가동률이 목표 이하가 될 때까지 "
               "초과 설비를 필요한 만큼(비례) 증설해 반복.")
    a, b = st.columns(2)
    target = a.number_input("목표 최대 가동률 (%)", 50.0, 95.0, 80.0, 5.0)
    it = b.number_input("최대 반복", 1, 15, 10)
    if st.button("목표 가동률 기준 설비 산정 실행 (반복당 약 20초)"):
        box, prog = st.empty(), st.progress(0.0)

        def cb(i, row):
            prog.progress(min(1.0, (i + 1) / (it + 1)))
            box.write(f"{i}단계 · CAPEX {row['CAPEX']}억 · 추가: {row['추가']}")
        st.session_state.fc_size = size_to_util(cfg, float(target), int(it), cb)
    if "fc_size" in st.session_state:
        new, df = st.session_state.fc_size
        st.dataframe(df.drop(columns=["_cfg"]), hide_index=True, width="stretch")
        if st.button("산정된 구성을 현재 구성으로 적용"):
            _set(new)
            with st.spinner("재실행 중…"):
                _run(new)
            st.rerun()


def bottleneck_view(r: dict, z: str):
    hw = r["hour_wait"].copy()
    if hw.empty:
        st.info("대기 기록 없음")
        return
    d0 = ts(f"{r['report_day']} 00:00") / 3600
    hw = hw[(hw["hour"] >= d0 - 6) & (hw["hour"] < d0 + 32)]
    hw["시각"] = hw["hour"].map(lambda h: clock(h * 3600))
    hw["영역"] = hw["zone"].map(lambda k: ZL.get(k, k))
    if z != "all":
        sub = hw[hw["zone"].isin(ZONE_WAIT_KEYS[z])]
        st.markdown(f"**{ZONE_NAMES[z]} — 시간대별 평균 대기(분)**")
        st.altair_chart(alt.Chart(sub).mark_bar().encode(
            x=alt.X("시각:O", sort=None, axis=alt.Axis(labelAngle=-60)), y="wait_min:Q", color="영역:N",
            tooltip=["영역", "시각", "wait_min", "jobs"]), width="stretch")
    st.markdown("**전 영역 히트맵 — 시간대 평균 대기(분)**")
    st.altair_chart(alt.Chart(hw).mark_rect().encode(
        x=alt.X("시각:O", sort=None, axis=alt.Axis(labelAngle=-60)), y=alt.Y("영역:N", sort=[ZL[k] for k in ZONES + ["pack_desk", "na_line"]]),
        color=alt.Color("wait_min:Q", title="대기(분)", scale=alt.Scale(scheme="orangered")),
        tooltip=["영역", "시각", "wait_min", "jobs"]), width="stretch")
    bt = bottlenecks(r)
    bt = bt[(bt["hour"] >= d0) & (bt["hour"] < d0 + 30) & (bt["bottleneck"] != "")]
    if len(bt):
        spans, cur = [], None
        for _, x in bt.iterrows():
            if cur and cur["zone"] == x["bottleneck"] and x["hour"] == cur["h1"] + 1:
                cur["h1"] = x["hour"]
                cur["max"] = max(cur["max"], x["wait_min"])
            else:
                cur = {"zone": x["bottleneck"], "h0": x["hour"], "h1": x["hour"], "max": x["wait_min"]}
                spans.append(cur)
        st.markdown("**언제 어디서** — " + " → ".join(
            f"{clock(s['h0'] * 3600)[6:]}–{clock((s['h1'] + 1) * 3600)[6:]} **{ZL.get(s['zone'], s['zone'])}**(최대 {s['max']:.0f}분)"
            for s in spans))
    dl = zone_delay(r)
    a, b = st.columns(2)
    if len(dl):
        a.markdown("**영역별 총 대기 (평가일)** — 가장 큰 영역이 우선 증설 대상")
        a.dataframe(pd.DataFrame({"영역": [ZL.get(k, k) for k in dl.index], "총 대기 (만 건·분)": (dl.values / 1e4).round(1)}),
                    hide_index=True, width="stretch")
    u = r["util_pct"]
    b.markdown("**설비 가동률 (전 구간)**")
    names = {"inbound": "하역", "depal": "디팔레타이저", "decant": "소분 셀", "pack_desk": "포장대", "na_line": "수작업 라인",
             "chute": "분류 슈트", "sortation": "팔레타이저", "cage_mover": "랩핑", "shipping": "상차"}
    b.dataframe(pd.DataFrame({"자원": [names[k] for k in names], "가동률 %": [u.get(k) for k in names]}),
                hide_index=True, width="stretch")


def autofix_view(cfg: CenterCfg):
    a, b, c, d = st.columns(4)
    mode = a.selectbox("방식", ["trial", "wait"], format_func=lambda m: {"trial": "정확: 모든 후보 +1 시험 (단계당 ~25초)",
                                                                     "wait": "빠름: 대기 가장 긴 영역 (단계당 ~5초)"}[m])
    target = b.number_input("목표 정시율 (포장·출고 모두, %)", 90.0, 100.0, 99.5, 0.5)
    steps = c.number_input("최대 단계", 1, 60, 12)
    excl = d.multiselect("추가하지 않을 설비", list(KNOBS), format_func=lambda k: KNOBS[k])
    if st.button("자동 해소 실행"):
        box = st.empty()
        prog = st.progress(0.0)

        def cb(i, row):
            prog.progress(min(1.0, (i + 1) / (steps + 1)))
            box.write(f"{i}단계 · 포장 {row['포장 정시율']}% · 출고 {row['출고 정시율']}% · 다음: {row['다음 추가']}")
        fn = auto_fix_trial if mode == "trial" else auto_fix
        st.session_state.fc_fix = fn(cfg, target, int(steps), cb, tuple(excl))
    if "fc_fix" in st.session_state:
        df = st.session_state.fc_fix
        show = df.drop(columns=["_cfg", "_knob"]).copy()
        if "최대 대기 영역" in show:
            show["최대 대기 영역"] = show["최대 대기 영역"].map(lambda k: ZL.get(k, k))
        st.dataframe(show, hide_index=True, width="stretch")
        st.altair_chart(alt.Chart(df.drop(columns=["_cfg"])).mark_line(point=True).encode(
            x="CAPEX:Q", y=alt.Y("출고 정시율:Q", scale=alt.Scale(zero=False)), tooltip=["단계", "추가 설비", "CAPEX", "출고 정시율"]),
            width="stretch")
        if st.button("마지막 단계 구성을 현재 구성으로 적용"):
            _set(df.iloc[-1]["_cfg"])
            with st.spinner("재실행 중…"):
                _run(df.iloc[-1]["_cfg"])
            st.rerun()
