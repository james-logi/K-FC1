"""홈 — 과제 소개 · 핵심 수치(실행 결과에서 읽음) · 기능 바로가기 · 공정 흐름."""
from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "out" / "runs"
PAGES: dict = {}          # app.py가 url_path → st.Page 로 채운다

CARDS = [
    ("plant", "3D SCADA", "3D 시뮬레이션 · 스카다", "입고부터 출고까지 6개 공정을 3D로 재생하고, 설비 대수 변경 시 즉시 재실행"),
    ("f1", "F1", "데이터 적재 · 검증", "주문 로그·SKU·로케이션 원천 데이터를 정제하고 결함과 자동화 커버리지 진단"),
    ("f2", "F2 · F3", "설정 · 실행", "스테이션·로봇·충전기·정책·인력을 설정하고 1주 연속 시뮬레이션 실행"),
    ("f4", "F4", "레이아웃 애니메이션", "랙·스테이션 배치 위에서 로봇과 빈의 움직임을 시간 순서로 재생"),
    ("f5", "F5", "KPI 대시보드", "일자·웨이브별 정시출고율, 시간대별 처리량, 백로그, 가동률, 정지 원인."),
    ("f6", "F6", "시나리오 · 대안 비교", "두 개 이상의 실행을 나란히 비교하고 CAPEX·OPEX 자동 계산"),
    ("f7", "F7", "병목 · 리스크 보고서", "병목 진단, 리스크 Top 5, 투자 권고와 부록 C 답안표."),
    ("invest", "DECISION", "투자 판단 기준", "1안(470억 내 최적)과 2안(가동률 80~90%)을 같은 기준으로 판정"),
]


def _k(name: str) -> dict | None:
    p = RUNS / name / "kpi.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _num(col, label: str, value: str, note: str):
    col.markdown(f'<div class="kafc-num"><span>{label}</span><b>{value}</b><p>{note}</p></div>', unsafe_allow_html=True)


def page_home():
    st.markdown(
        '<div class="kafc-hero"><small>K-AFC NO.1 · INVESTMENT DECISION SIMULATION</small>'
        "<h1>24시간 무인 풀필먼트센터, 투자해도 되는가</h1>"
        "<p>장비 3사 통합 제안(기준안 B0)을 주문 로그·PoC·고장 이벤트로 검증하고, 피크일(11/11) 도착보장 마감과 "
        "2028년 물량 +35%를 견디는 구성을 시뮬레이션으로 도출. 화면의 모든 수치는 이 시스템의 실행 결과.</p></div>",
        unsafe_allow_html=True)

    # ---------------------------------------------------------------- 핵심 수치
    st.markdown('<div class="kafc-sec">KEY <em>RESULTS</em></div>'
                '<div class="kafc-sec-sub">S2 현실 운영 조건(PoC 성능 · 고장·잼 · 소모품 · 근무조) 기준</div>', unsafe_allow_html=True)
    b0, p1, p2 = _k("B0_S2"), _k("R4_wip10"), _k("R7b_st12_rb200_ch20_wip10")
    c = st.columns(4, gap="large")
    if b0:
        d = b0["days"]["11/11"]
        _num(c[0], "벤더 기준안 B0 · 11/11 정시출고율", f"{d['on_time_pct']}%",
             f"W4 도착보장 {d['W4_on_time_pct']}% — 그대로는 승인 불가")
    if p1:
        _num(c[1], "1안 · 470억 한도 내 최적", f"<em>{p1['capex']['capex']}</em>억",
             f"11/11 {p1['days']['11/11']['on_time_pct']}% · 연 OPEX {p1['opex']['opex']}억")
    if p2:
        pw = p2["peak_window_1111"]
        u = max(pw["arm_pct"]["가동"], pw["robot_pct"]["작업"], pw["charger_util_pct"])
        _num(c[2], "2안 · 설비 가동률 80~90%", f"<em>{p2['capex']['capex']}</em>억",
             f"피크 최대 가동률 {u}% · 한도 대비 {p2['capex']['capex'] - 470:+.1f}억")
    n = len([d for d in RUNS.iterdir() if (d / "kpi.json").exists()]) if RUNS.exists() else 0
    _num(c[3], "누적 시뮬레이션 실행", f"{n}건", "1주 연속 실행 · 이벤트 로그 · KPI 저장")

    # ---------------------------------------------------------------- 바로가기
    st.markdown('<div class="kafc-sec">SERVICE <em>MENU</em></div>'
                '<div class="kafc-sec-sub">데이터 → 시뮬레이션 → 비교 → 판단으로 이어지는 순서</div>', unsafe_allow_html=True)
    for row in (CARDS[:4], CARDS[4:]):
        cols = st.columns(4, gap="medium")
        for col, (path, tag, name, desc) in zip(cols, row):
            with col.container(key=f"kafc_card_{path}"):
                st.markdown(f'<div class="kafc-card-k">{tag}</div><div class="kafc-card-t">{name}</div>'
                            f'<div class="kafc-card-d">{desc}</div>', unsafe_allow_html=True)
                if path in PAGES:
                    st.page_link(PAGES[path], label="바로가기 →")

    # ---------------------------------------------------------------- 공정 흐름
    flow = [("01", "입고"), ("02", "입고 처리 · 소분"), ("03", "보관 (Skypod)"), ("04", "피스피킹 · 폴리백 포장"), ("05", "출고 처리 · 팔레트"), ("06", "출고")]
    st.markdown('<div class="kafc-band"><div style="font-weight:800;font-size:17px;color:#333;margin-bottom:4px">공정 흐름</div>'
                '<div style="color:#777;font-size:13.5px;margin-bottom:12px">왼쪽 공정별 메뉴를 누르면 해당 공정의 3D 화면과 설비 구성으로 이동</div>'
                '<div class="kafc-flow">' + "".join(f"<div><b>{a}</b>{b}</div>" for a, b in flow) + "</div></div>",
                unsafe_allow_html=True)
    st.markdown('<div class="kafc-foot">K-AFC 1호 투자판단 시뮬레이션 · 2026 물류시설시뮬레이션 · '
                "교육용 가상·가공 데이터이며 실제 기업·장비 제조사의 계획·성능과 무관</div>", unsafe_allow_html=True)
