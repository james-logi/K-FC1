"""공통 디자인 — 흰 바탕 · 남색(#0A4A9B) 포인트 · 얇은 회색 구분선의 학교 홈페이지형 레이아웃.

apply()      전역 CSS
header(...)  상단 로고 + 가로 메뉴 (현재 페이지 밑줄)
sidebar(...) 좌측 HOME 버튼 + 공정별 버튼 메뉴
"""
from __future__ import annotations

import streamlit as st

NAVY, NAVY_D, INK, GRAY, LINE, BAND = "#0A4A9B", "#08397A", "#333333", "#777777", "#DDDDDD", "#F4F6F9"

CSS = f"""
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');

/* ---------- 바탕 · 본문 폭 ---------- */
[data-testid="stHeader"] {{ background: #fff; border-bottom: 1px solid {LINE}; height: 0; }}
.block-container {{ padding-top: 3rem; padding-bottom: 3rem; max-width: 1480px; }}
h1, h2, h3, h4 {{ color: {INK}; font-weight: 700; letter-spacing: -0.02em; }}
h2 {{ font-size: 1.55rem; }}
h3 {{ font-size: 1.25rem; }}
h4 {{ font-size: 1.08rem; }}
[data-testid="stHeadingWithActionElements"] a[href^="#"] {{ display: none; }}

/* 페이지 제목: 왼쪽 남색 막대 */
.kafc-title {{ display: flex; align-items: baseline; gap: 14px; margin: 6px 0 4px; padding-bottom: 14px; border-bottom: 2px solid {INK}; }}
.kafc-title b {{ font-size: 1.6rem; font-weight: 800; color: {INK}; letter-spacing: -0.03em; }}
.kafc-title span {{ font-size: .92rem; color: {GRAY}; }}
.kafc-title i {{ font-style: normal; font-size: .8rem; font-weight: 700; color: {NAVY}; border: 1px solid {NAVY}; padding: 1px 8px; }}

/* ---------- 상단 로고 + 가로 메뉴 ---------- */
.st-key-kafc_top {{ border-bottom: 1px solid {LINE}; margin: 0 0 1.2rem; gap: 0; }}
.kafc-brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 0 10px; border-bottom: 1px solid {LINE}; }}
.st-key-kafc_top [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap; }}
.kafc-brand .mk {{ width: 34px; height: 34px; background: {NAVY}; color: #fff; font-weight: 800; font-size: 13px;
                  display: flex; align-items: center; justify-content: center; letter-spacing: -0.04em; }}
.kafc-brand .tx b {{ display: block; font-size: 16px; font-weight: 800; color: {INK}; letter-spacing: -0.03em; line-height: 1.15; }}
.kafc-brand .tx span {{ display: block; font-size: 11.5px; color: {GRAY}; line-height: 1.2; }}
.st-key-kafc_top [data-testid="stPageLink"] a {{ justify-content: center; padding: 14px 2px 12px; border-radius: 0;
     border-bottom: 3px solid transparent; background: transparent !important; }}
.st-key-kafc_top [data-testid="stPageLink"] a p {{ font-size: clamp(12px, 1.05vw, 15.5px); font-weight: 700; color: {INK}; white-space: nowrap; }}
.st-key-kafc_top [data-testid="stPageLink"] a:hover {{ border-bottom-color: {LINE}; }}
.st-key-kafc_top [data-testid="stPageLink"] a:hover p {{ color: {NAVY}; }}
[class*="st-key-kafc_nav_on"] [data-testid="stPageLink"] a {{ border-bottom-color: {NAVY} !important; }}
[class*="st-key-kafc_nav_on"] [data-testid="stPageLink"] a p {{ color: {NAVY} !important; }}

/* ---------- 좌측 사이드바 ---------- */
[data-testid="stSidebar"] {{ border-right: 1px solid {LINE}; }}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {{ padding-top: 0.6rem; }}
.kafc-who {{ border-top: 3px solid {NAVY}; border-bottom: 1px solid {LINE}; padding: 12px 2px 10px; margin-bottom: 14px; }}
.kafc-who .org {{ font-size: 14.5px; font-weight: 800; color: {NAVY}; letter-spacing: -0.02em; margin-bottom: 6px; }}
.kafc-who .row {{ display: flex; gap: 10px; font-size: 13.5px; line-height: 1.7; }}
.kafc-who .row span {{ width: 42px; color: {GRAY}; }}
.kafc-who .row b {{ color: {INK}; font-weight: 700; }}
.kafc-side-h {{ font-size: 12px; font-weight: 700; color: {GRAY}; letter-spacing: .08em; margin: 18px 0 6px; }}
.kafc-side-h b {{ color: {NAVY}; }}
.st-key-kafc_side button > div {{ justify-content: flex-start; width: 100%; }}
.st-key-kafc_side button {{ justify-content: flex-start; border-radius: 0; border: 0; border-bottom: 1px solid {LINE};
     background: #fff; padding: 11px 12px; min-height: 0; }}
.st-key-kafc_side button p {{ font-size: 14.5px; font-weight: 600; color: {INK}; }}
.st-key-kafc_side button:hover {{ background: {BAND}; }}
.st-key-kafc_side button:hover p {{ color: {NAVY}; }}
.st-key-kafc_side [data-testid="stBaseButton-primary"] {{ background: {NAVY}; border-bottom-color: {NAVY}; }}
.st-key-kafc_side [data-testid="stBaseButton-primary"] p {{ color: #fff !important; }}
.st-key-kafc_side [data-testid="stBaseButton-primary"]:hover {{ background: {NAVY_D}; }}
.st-key-kafc_side {{ border-top: 2px solid {INK}; gap: 0 !important; }}
.st-key-kafc_home button {{ border: 1px solid {NAVY}; border-radius: 0; background: #fff; }}
.st-key-kafc_home button p {{ color: {NAVY}; font-weight: 700; letter-spacing: .06em; }}
.st-key-kafc_home button:hover {{ background: {NAVY}; }}
.st-key-kafc_home button:hover p {{ color: #fff; }}

/* ---------- 버튼 · 탭 · 지표 · 표 ---------- */
.stButton button, .stDownloadButton button {{ border-radius: 2px; font-weight: 600; }}
[data-testid="stBaseButton-primary"] {{ background: {NAVY}; border-color: {NAVY}; }}
[data-testid="stBaseButton-primary"]:hover {{ background: {NAVY_D}; border-color: {NAVY_D}; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 0; border-bottom: 1px solid {LINE}; }}
.stTabs [data-baseweb="tab"] {{ padding: 10px 18px; }}
.stTabs [data-baseweb="tab"] p {{ font-size: 15px; font-weight: 600; color: {GRAY}; }}
.stTabs [aria-selected="true"] p {{ color: {NAVY}; font-weight: 700; }}
.stTabs [data-baseweb="tab-highlight"] {{ background: {NAVY}; height: 3px; }}
[data-testid="stMetric"] {{ border: 1px solid {LINE}; border-top: 2px solid {NAVY}; padding: 10px 10px 8px; background: #fff; }}
[data-testid="stMetricValue"] > div {{ font-size: clamp(1.05rem, 1.55vw, 1.7rem); }}
[data-testid="stMetricDelta"] {{ font-size: 12px; }}
[data-testid="stSidebar"] [data-testid="stMetric"] {{ border-top-width: 1px; }}
[data-testid="stMetricLabel"] p {{ font-size: 13px; color: {GRAY}; font-weight: 600; }}
[data-testid="stMetricValue"] {{ font-weight: 800; color: {INK}; letter-spacing: -0.02em; }}
[data-testid="stExpander"] details {{ border-radius: 0; }}
[data-testid="stAlert"] {{ border-radius: 0; }}
hr {{ border-color: {LINE}; }}

/* ---------- 홈 ---------- */
.kafc-hero {{ background: {NAVY}; color: #fff; padding: 46px 48px 40px; margin: 0 0 34px; }}
.kafc-hero small {{ font-size: 13px; letter-spacing: .14em; opacity: .75; }}
.kafc-hero h1 {{ color: #fff; font-size: 2.15rem; font-weight: 800; margin: 8px 0 12px; letter-spacing: -0.03em; padding: 0; }}
.kafc-hero p {{ font-size: 15px; opacity: .88; margin: 0; line-height: 1.7; max-width: 860px; }}
.kafc-sec {{ text-align: center; font-size: 1.9rem; font-weight: 800; color: {INK}; letter-spacing: -0.02em; margin: 34px 0 6px; }}
.kafc-sec em {{ font-style: normal; color: {NAVY}; }}
.kafc-sec-sub {{ text-align: center; color: {GRAY}; font-size: 14px; margin-bottom: 22px; }}
.kafc-num {{ border-top: 2px solid {INK}; padding: 16px 4px 6px; }}
.kafc-num span {{ display: block; font-size: 13px; color: {GRAY}; font-weight: 600; }}
.kafc-num b {{ display: block; white-space: nowrap; font-size: clamp(1.3rem, 2.2vw, 1.9rem); font-weight: 800; color: {INK}; letter-spacing: -0.03em; margin: 4px 0 2px; }}
.kafc-num b em {{ font-style: normal; color: {NAVY}; }}
.kafc-num p {{ font-size: 13px; color: {GRAY}; margin: 0; line-height: 1.5; }}
[class*="st-key-kafc_card"] {{ border: 1px solid {LINE}; padding: 18px 18px 12px; background: #fff; height: 100%; }}
[class*="st-key-kafc_card"]:hover {{ border-color: {NAVY}; }}
.kafc-card-k {{ font-size: 12px; font-weight: 700; color: {NAVY}; letter-spacing: .08em; }}
.kafc-card-t {{ font-size: 17px; font-weight: 800; color: {INK}; margin: 4px 0 6px; letter-spacing: -0.02em; }}
.kafc-card-d {{ font-size: 13.5px; color: {GRAY}; line-height: 1.6; min-height: 64px; }}
[class*="st-key-kafc_card"] [data-testid="stPageLink"] a {{ padding: 0; background: transparent !important; }}
[class*="st-key-kafc_card"] [data-testid="stPageLink"] a p {{ color: {NAVY}; font-weight: 700; font-size: 13.5px; }}
.kafc-band {{ background: {BAND}; padding: 26px 30px; margin-top: 34px; border-top: 1px solid {LINE}; }}
.kafc-flow {{ display: flex; gap: 0; margin-top: 4px; }}
.kafc-flow div {{ flex: 1; border: 1px solid {LINE}; border-right: 0; background: #fff; padding: 12px 10px; text-align: center; font-size: 13.5px; }}
.kafc-flow div:last-child {{ border-right: 1px solid {LINE}; }}
.kafc-flow div b {{ display: block; color: {NAVY}; font-size: 12px; letter-spacing: .06em; }}
.kafc-foot {{ color: #999; font-size: 12px; border-top: 1px solid {LINE}; margin-top: 40px; padding-top: 14px; }}
</style>
"""


def apply():
    st.markdown(CSS, unsafe_allow_html=True)


def title(name: str, sub: str = "", tag: str = ""):
    """페이지 제목 — 굵은 제목 + 회색 설명 + 기능 번호 꼬리표."""
    st.markdown(f'<div class="kafc-title">{f"<i>{tag}</i>" if tag else ""}<b>{name}</b><span>{sub}</span></div>',
                unsafe_allow_html=True)


def header(pages: list, current_title: str, labels: dict):
    """상단 로고 + 가로 메뉴. pages: st.Page 목록, labels: page.title → 메뉴 글자."""
    with st.container(key="kafc_top"):
        st.markdown('<div class="kafc-brand"><div class="mk">AFC</div><div class="tx"><b>K-AFC 1호</b>'
                         '<span>무인 풀필먼트센터 투자판단 시뮬레이션</span></div></div>', unsafe_allow_html=True)
        cols = st.columns(len(pages), gap=None)
        for i, (c, p) in enumerate(zip(cols, pages)):
            on = p.title == current_title
            with c.container(key=f"kafc_nav_on_{i}" if on else f"kafc_nav_{i}"):
                st.page_link(p, label=labels.get(p.title, p.title))


def sidebar(menu: list, names: dict, current: str, on_home, on_zone, home_active: bool):
    """좌측: HOME 버튼 + 공정별 버튼 메뉴. 현재 공정은 남색으로 채운다."""
    sb = st.sidebar
    sb.markdown('<div class="kafc-who"><div class="org">인천대 동북아물류대학원</div>'
                '<div class="row"><span>발표자</span><b>정승현</b></div>'
                '<div class="row"><span>학번</span><b>202552005</b></div></div>', unsafe_allow_html=True)
    sb.button("HOME", key="kafc_home", width="stretch", on_click=on_home)
    sb.markdown('<div class="kafc-side-h"><b>K-AFC</b> 공정별 메뉴</div>', unsafe_allow_html=True)
    with sb.container(key="kafc_side"):
        for k in menu:
            active = (not home_active) and k == current
            st.button(names[k], key=f"kafc_z_{k}", width="stretch", type="primary" if active else "secondary",
                      on_click=on_zone, args=(k,))
