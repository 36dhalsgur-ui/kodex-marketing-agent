"""KODEX 마케팅 AI Agent — 홈 + 채널 탭 구조.

워크플로: 모니터링(시장 트렌드·채널) → 마케팅 효과 측정(DiD) → 주간 리포트.
DiD는 KODEX 처치군 고정 · KRX 공식 분류가 같은 경쟁 ETF 대조군 · 13주 베이스라인 ·
Z-score→Sigmoid 0~100점 설계를 따른다.
"""

import datetime as dt
import hashlib
import importlib
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data as D
import report_template as RT

# 배포 환경 핫리로드 시 data 모듈이 구버전으로 캐시되면 필수 함수가 없어
# 앱 전체가 죽는다 — 필수 속성 누락 시 강제 재로드로 자가 복구한다.
_REQUIRED_ATTRS = (
    "kodex_etfs", "control_group", "did_series", "did_score", "detect_marketing_events", "classify_marketing_events",
    "load_etf_flows", "real_netbuy_frame", "launch_niche_review", "classify_etf", "etf_brand_of",
    "marketed_kodex", "expansion_marketing_candidates", "etf_product_type", "build_recommendations",
    "fetch_regulations", "fetch_regulation_news", "REG_RELEVANT", "REG_EXCLUDE",
    "fetch_laws", "LAW_TARGETS",
    "build_insights", "fetch_youtube", "fetch_datalab", "fetch_weekly_market", "fetch_news_mentions",
    "NEWS_KW_PATTERNS", "fetch_blogs", "BRAND_BLOGS", "fetch_partners", "PARTNER_CHANNELS", "ETF_CONTENT_PAT",
    "theme_signal_board", "demo_theme_flows", "signal_label",
    "DATALAB_GROUPS", "DATALAB_KEYWORDS", "ISSUERS", "BASELINE_WEEKS", "ZSCORE_WINDOW", "LAPLACE_ALPHA",
)
if any(not hasattr(D, a) for a in _REQUIRED_ATTRS):
    D = importlib.reload(D)

# 위 목록은 사람이 관리해서 새 함수를 추가할 때 빠뜨리기 쉽다(실제로 반복 발생).
# 이름 존재 여부만 보면 '시그니처만 바뀐 기존 함수'를 놓친다(실측: detect_marketing_events에
# 인자를 추가했는데 이름이 이미 있어 재로드가 안 걸렸다). 소스 해시를 직접 대조한다.
# report_template.py도 같이 본다 — data.py만 감시해서 리포트 문구를 고쳐도
# 화면이 그대로였다(실측 2026-08-08: 리드 문단 축약이 반영되지 않음).
for _mod, _name in ((D, "data.py"), (RT, "report_template.py")):
    try:
        _sig = hashlib.md5((Path(__file__).parent / _name).read_bytes()).hexdigest()
        if getattr(_mod, "_SRC_SIG", None) != _sig:
            _mod = importlib.reload(_mod)
            _mod._SRC_SIG = _sig
            if _name == "data.py":
                D = _mod
            else:
                RT = _mod
    except Exception:
        pass


def news_link(query: str) -> str:
    """구글 뉴스 검색 링크 (data 모듈 버전과 무관한 자체 폴백)."""
    return f"https://news.google.com/search?q={quote(query)}&hl=ko&gl=KR&ceid=KR%3Ako"


# ──────────────────────────────────────────────
# 페이지 설정 & 스타일
# ──────────────────────────────────────────────
st.set_page_config(
    page_title="KODEX ETF 마케팅 AI Agent",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",   # 태블릿·모바일에서 본문을 가리지 않게 — 왼쪽 위 › 로 펼친다
)

# ── Streamlit 전역 단축키(C=캐시 삭제, R=재실행) 무력화
# 본문에서 텍스트를 복사하다 ⌘를 먼저 떼면 'C'만 눌린 것으로 잡혀
# "Clear caches" 확인창이 뜬다(실측). 데이터 조회용 대시보드에서 캐시를
# 통째로 날리는 단축키가 오타 한 번에 걸리는 건 위험 대비 이득이 없다.
# 입력창 안에서는 원래 동작하지 않으므로 그 바깥에서만 가로챈다.
st.components.v1.html(
    """
    <script>
    const doc = window.parent.document;
    if (!doc.__hotkeyGuard) {
        doc.__hotkeyGuard = true;
        doc.addEventListener("keydown", (e) => {
            if (e.metaKey || e.ctrlKey || e.altKey) return;   // ⌘C·^C 등은 통과
            const t = e.target;
            const tag = (t && t.tagName || "").toLowerCase();
            if (tag === "input" || tag === "textarea" || (t && t.isContentEditable)) return;
            if (["c", "C", "r", "R"].includes(e.key)) {
                e.stopImmediatePropagation();
            }
        }, true);   // 캡처 단계에서 먼저 잡는다
    }
    </script>
    """,
    height=0,
)

# ── 컬러 시스템 — 삼성자산운용 브랜드 계열
# 브랜드 블루를 정체성으로, 구조는 네이비로. 중립색은 푸른기를 살짝 섞어
# 범용 회색조가 아니라 이 팔레트에서 고른 색으로 읽히게 한다.
BRAND = "#1428A0"       # 삼성 블루 — 브랜드 앵커(상단 바·강조·활성 탭)
BRAND_SOFT = "#EAEEF9"  # 브랜드 연배경
NAVY = "#1F3A6E"        # 구조색 — 제목·표 헤더·규칙선
INK = "#141B2D"
MUTED = "#5B6478"
FAINT = "#93A0B4"
LINE = "#E3E8EF"
RED = "#D0342C"         # 상승(한국 관례) — 데이터 전용
COOL = "#2A62B8"        # 하락 — 데이터 전용
GRAY = MUTED
# 표면 위계 — 페이지 / 패널 / 카드를 구분해야 '떠 있는' 느낌이 생긴다
BG_PAGE = "#F6F8FB"     # 페이지 바탕 (흰 배경에 흰 카드 → 평면적이던 문제)
BG_PANEL = "#FBFCFE"    # 사이드바
BG_CARD = "#FFFFFF"

st.markdown(
    f"""
    <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');

    /* 폰트 — Streamlit 기본(Source Sans)이 우선해 앱 전체가 기본 폰트로 렌더되던 문제.
       .stApp에 지정하고 아이콘을 제외한 전 요소가 상속하도록 강제한다. */
    .stApp {{
        font-family: 'Pretendard', -apple-system, BlinkMacSystemFont,
                     'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif;
        color: {INK}; background: {BG_PAGE};
        font-variant-numeric: tabular-nums; font-feature-settings: 'tnum' 1;
        /* 한글은 기본값이면 단어 중간에서 끊긴다("감지"/"된"). 어절 단위로만 줄바꿈하되,
           한 어절이 줄보다 길면 넘치지 않게 예외적으로 쪼갠다. */
        word-break: keep-all; overflow-wrap: break-word;
    }}
    .stApp *:not([data-testid="stIconMaterial"]):not([class*="material-symbols"]) {{
        font-family: inherit;
    }}

    .block-container {{ padding-top: 1.1rem; padding-bottom: 4rem; max-width: 1320px; }}
    #MainMenu, footer {{ visibility: hidden; }}
    header[data-testid="stHeader"] {{ background: transparent; height: 0; }}

    /* 사이드바 — 기본 위젯 나열이 아니라 설정 패널로 */
    [data-testid="stSidebar"] {{ background: {BG_PANEL}; border-right: 1px solid {LINE}; }}
    [data-testid="stSidebar"] label p {{
        font-size: 0.75rem !important; font-weight: 700 !important; color: {MUTED} !important;
    }}
    [data-testid="stSidebar"] [data-baseweb="select"] > div {{
        border-radius: 8px; border-color: {LINE}; background: #fff;
    }}
    [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {{
        border-radius: 8px; border: 1px dashed {LINE}; background: #fff;
    }}
    [data-testid="stSidebar"] hr {{ margin: 1.1rem 0; border-color: {LINE}; }}
    /* 슬라이더를 브랜드색으로 (기본 빨강 제거) */
    [data-testid="stSidebar"] [role="slider"] {{ background: {BRAND} !important; }}
    [data-testid="stSidebar"] [data-baseweb="slider"] [data-testid="stThumbValue"] {{
        color: {BRAND} !important;
    }}

    /* 브랜드 앵커 — 리포트(PDF) 상단 바와 동일한 장치 */
    .block-container::before {{
        content: ""; position: fixed; top: 0; left: 0; right: 0; height: 4px;
        background: {BRAND}; z-index: 999;
    }}

    button[data-baseweb="tab"] {{ font-weight: 700; }}
    button[data-baseweb="tab"] p {{ font-size: 0.92rem !important; }}
    button[data-baseweb="tab"][aria-selected="true"] p {{ color: {BRAND} !important; }}
    [data-baseweb="tab-highlight"] {{ background-color: {BRAND} !important; }}

    /* 홈 — 주간 종합 리드 */
    .home-lead {{
        background: linear-gradient(135deg, {NAVY} 0%, {BRAND} 140%);
        border-radius: 12px; padding: 20px 24px; color: #fff;
    }}
    .home-lead .hl-k {{
        font-size: 0.64rem; font-weight: 700; letter-spacing: .16em; opacity: .72;
    }}
    .home-lead .hl-t {{ font-size: 1.02rem; font-weight: 600; line-height: 1.7; margin-top: 7px; }}
    .home-lead b {{ font-weight: 800; }}

    /* 홈 — 지수 스트립 (카드 나열 → 구분선 한 줄) */
    .mkt-strip {{
        display: flex; background: {BG_CARD}; border: 1px solid {LINE};
        border-radius: 10px; overflow: hidden;
    }}
    .mkt-cell {{ flex: 1; padding: 11px 14px; border-left: 1px solid {LINE}; }}
    .mkt-cell:first-child {{ border-left: none; }}
    .mkt-n {{ font-size: 0.64rem; font-weight: 700; letter-spacing: .07em; color: {FAINT};
        text-transform: uppercase; }}
    .mkt-v {{ font-size: 1.02rem; font-weight: 800; margin-top: 3px; color: {INK};
        font-variant-numeric: tabular-nums; letter-spacing: -.01em;
        display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }}
    /* 전일 등락률 — 지수값 옆 수식어라 한 급 작게 */
    .mkt-d {{ font-size: 0.82rem; font-weight: 700; }}
    .mkt-s {{ font-size: 0.68rem; color: {FAINT}; margin-top: 2px;
        font-variant-numeric: tabular-nums; }}

    /* 홈 — KPI (하나만 주인공) */
    .kpi2 {{ background: {BG_CARD}; border: 1px solid {LINE}; border-radius: 10px;
        padding: 14px 16px; height: 100%; }}
    .kpi2.lead {{ border-color: {BRAND}; box-shadow: 0 0 0 3px {BRAND_SOFT}; }}
    .kpi2 .k {{ font-size: 0.64rem; font-weight: 700; letter-spacing: .08em; color: {FAINT};
        text-transform: uppercase; }}
    .kpi2 .v {{ font-size: 1.12rem; font-weight: 800; color: {INK}; margin-top: 5px;
        line-height: 1.3; letter-spacing: -.01em; }}
    .kpi2 .s {{ font-size: 0.74rem; color: {MUTED}; margin-top: 4px; line-height: 1.5; }}

    /* 헤더 — 아이덴티티 + 데이터 신선도 상태를 한 줄에 (모니터링 도구의 기본 정보) */
    .apphead {{
        display: flex; align-items: flex-end; justify-content: space-between; gap: 24px;
        padding: 2px 0 14px; border-bottom: 1px solid {LINE}; margin-bottom: 2px;
    }}
    .agent-overline {{
        font-size: 0.62rem; font-weight: 800; letter-spacing: 0.18em;
        color: {BRAND}; margin-bottom: 7px;
    }}
    .agent-title {{
        font-size: 1.72rem; font-weight: 800; color: {INK};
        letter-spacing: -0.035em; line-height: 1.15;
    }}
    .agent-sub {{ font-size: 0.82rem; color: {MUTED}; margin-top: 6px; letter-spacing: -0.01em; }}
    .head-meta {{ display: flex; gap: 18px; white-space: nowrap; }}
    .hm-item {{ text-align: right; }}
    .hm-k {{ font-size: 0.6rem; font-weight: 700; letter-spacing: .09em; color: {FAINT};
        text-transform: uppercase; }}
    .hm-v {{ font-size: 0.82rem; font-weight: 700; color: {INK}; margin-top: 3px; }}
    .hm-dot {{ display: inline-block; width: 6px; height: 6px; border-radius: 50%;
        background: #2E9E62; margin-right: 5px; vertical-align: middle; }}

    .idx-strip {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 4px 0; }}
    .idx-card {{
        flex: 1; min-width: 128px; background: {BG_CARD};
        border: 1px solid {LINE}; border-radius: 10px; padding: 12px 14px;
    }}
    .idx-name {{
        font-size: 0.66rem; font-weight: 600; letter-spacing: 0.07em;
        color: {FAINT}; margin-bottom: 6px; text-transform: uppercase;
    }}
    .idx-val {{
        font-size: 1.1rem; font-weight: 700; color: {INK};
        letter-spacing: -0.01em; font-variant-numeric: tabular-nums;
    }}
    .idx-chg {{
        font-size: 0.75rem; font-weight: 600; margin-top: 3px;
        font-variant-numeric: tabular-nums;
    }}
    .idx-up {{ color: {RED}; }}
    .idx-down {{ color: {COOL}; }}
    .idx-group {{
        font-size: 0.62rem; font-weight: 700; letter-spacing: 0.14em;
        color: {FAINT}; margin: 14px 0 6px;
    }}

    /* 시그널 보드 — 단일 표(헤더 1회) · 행 높이를 낮춰 정보밀도를 올린다 */
    table.sig-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
    table.sig-table th {{
        font-size: 0.62rem; font-weight: 800; letter-spacing: 0.1em; color: {MUTED};
        text-transform: uppercase; text-align: left; padding: 0 10px 7px;
        border: none; border-bottom: 1.5px solid {NAVY}; white-space: nowrap;
    }}
    table.sig-table th.num, table.sig-table td.num {{ text-align: right; }}
    table.sig-table td {{
        font-size: 0.85rem; padding: 9px 10px; text-align: left; border: none;
        font-variant-numeric: tabular-nums; color: {INK}; vertical-align: top;
    }}
    table.sig-table tbody tr:hover td {{ background: #FAFBFD; }}
    .sig-pos {{ color: {RED}; font-weight: 700; }}
    .sig-neg {{ color: {COOL}; font-weight: 700; }}
    table.sig-table td.flow-cell {{
        font-size: 0.74rem; color: {MUTED}; line-height: 1.7;
        font-weight: 500; text-align: right;
    }}

    /* 섹션 헤더 — 좌측 브랜드 룰로 위계를 만든다 */
    .sec-tag {{
        font-size: 0.62rem; font-weight: 800; letter-spacing: 0.16em;
        color: {BRAND}; margin-bottom: 7px;
    }}
    .sec-title {{
        font-size: 1.42rem; font-weight: 800; color: {INK}; letter-spacing: -0.032em;
        line-height: 1.25; padding-left: 12px; border-left: 3px solid {BRAND};
    }}
    /* max-width에 ch를 쓰면 안 된다 — ch는 숫자 '0' 폭 기준이라 한글은 약 2배를 차지해
       78ch가 실제로는 39글자 남짓에서 끊긴다. 폭은 상위 컨테이너에 맡긴다. */
    .sec-desc {{ font-size: 0.83rem; color: {MUTED}; margin-top: 6px; padding-left: 15px;
        line-height: 1.6; }}

    /* 카드 — 테두리 대신 옅은 그림자로 페이지 바탕 위에 띄운다 */
    .card {{
        background: {BG_CARD}; border: 1px solid #EDF1F6; border-radius: 12px;
        padding: 18px 20px; height: 100%;
        box-shadow: 0 1px 2px rgba(20,27,45,.04), 0 4px 12px rgba(20,27,45,.03);
    }}
    .card-title {{
        font-size: 0.9rem; font-weight: 800; color: {INK}; margin-bottom: 11px;
        letter-spacing: -0.015em;
    }}

    /* KPI */
    .kpi-card {{
        background: {BG_CARD}; border: 1px solid {LINE}; border-radius: 12px;
        padding: 16px 18px; height: 100%;
    }}
    .kpi-label {{
        font-size: 0.64rem; font-weight: 700; letter-spacing: 0.12em;
        color: {FAINT}; text-transform: uppercase;
    }}
    .kpi-value {{
        font-size: 1.25rem; font-weight: 800; color: {INK}; margin-top: 7px;
        letter-spacing: -0.01em; line-height: 1.3;
    }}
    .kpi-sub {{ font-size: 0.76rem; color: {MUTED}; margin-top: 4px; font-variant-numeric: tabular-nums; }}

    /* DiD */
    .did-step {{
        background: #FAFBFC; border: 1px solid {LINE}; border-radius: 10px;
        padding: 14px 16px; height: 100%;
    }}
    .did-step-no {{ font-size: 0.64rem; font-weight: 700; letter-spacing: 0.12em; color: {FAINT}; }}
    .did-step-name {{ font-size: 0.88rem; font-weight: 700; color: {INK}; margin: 4px 0 6px; }}
    .did-step-val {{
        font-size: 1.3rem; font-weight: 800; color: {NAVY};
        font-variant-numeric: tabular-nums; letter-spacing: -0.01em;
    }}
    .did-step-desc {{ font-size: 0.74rem; color: {MUTED}; margin-top: 5px; line-height: 1.5; }}
    .did-result {{
        background: {NAVY}; border-radius: 10px; padding: 18px 20px;
        color: white;
    }}
    .did-result-label {{ font-size: 0.66rem; font-weight: 600; letter-spacing: 0.1em; opacity: 0.65; }}
    .did-result-val {{
        font-size: 2rem; font-weight: 800; letter-spacing: -0.02em; margin-top: 2px;
        font-variant-numeric: tabular-nums;
    }}
    .did-result-note {{ font-size: 0.78rem; opacity: 0.78; margin-top: 5px; line-height: 1.55; }}
    .score-track {{
        background: rgba(255,255,255,0.18); border-radius: 99px; height: 8px;
        margin-top: 12px; overflow: hidden;
    }}
    .score-fill {{ background: #7FE0A7; height: 100%; border-radius: 99px; }}

    /* 키워드 */
    .kw-row {{
        display: flex; align-items: center; justify-content: space-between;
        padding: 10px 2px; border-bottom: 1px solid #F2F4F7; font-size: 0.86rem;
    }}
    .kw-row:last-child {{ border-bottom: none; }}
    .kw-name {{ font-weight: 600; color: {INK}; }}
    .kw-badge {{
        font-size: 0.7rem; font-weight: 700; border-radius: 5px; padding: 3px 8px;
        font-variant-numeric: tabular-nums; white-space: nowrap;
    }}
    .kw-rise {{ background: #FEF1F2; color: #D63C48; }}
    .kw-ok {{ background: #ECFDF5; color: #0E9F6E; }}
    .kw-fall {{ background: #EFF5FF; color: #2A6FDB; }}
    .kw-flat {{ background: #F2F4F7; color: {MUTED}; }}
    .kw-warn {{ background: #FFF6E6; color: #B3730A; }}
    .kw-none {{ background: transparent; border: 1px dashed #CBD5E1; color: {FAINT}; }}
    .kw-shift {{ background: #F5F0FF; color: #7C3AED; }}
    a.kw-link, a.kw-link * {{ text-decoration: none !important; color: inherit; }}
    a.kw-link {{ display: block; }}
    a.kw-link:hover .kw-name {{ color: {NAVY}; text-decoration: underline !important; }}
    .kw-cols {{ display: flex; gap: 32px; }}
    .kw-col {{ flex: 1; min-width: 0; }}

    /* 유튜브 실썸네일 카드 */
    .yt-card {{
        background: {BG_CARD}; border: 1px solid {LINE}; border-radius: 12px;
        overflow: hidden; margin-bottom: 4px;
    }}
    .yt-real-thumb {{ display: block; position: relative; }}
    .yt-real-thumb img {{ width: 100%; aspect-ratio: 16/9; object-fit: cover; display: block; }}
    .yt-brand-chip {{
        position: absolute; top: 8px; left: 8px; font-size: 0.62rem; font-weight: 800;
        letter-spacing: 0.06em; color: white; background: rgba(10,16,40,0.72);
        border-radius: 5px; padding: 3px 8px;
    }}
    .yt-card, .yt-card * {{ text-decoration: none !important; }}
    .yt-body {{ padding: 11px 13px 12px; }}
    .yt-title {{
        display: block; font-size: 0.8rem; font-weight: 700; color: {INK};
        line-height: 1.45; margin-bottom: 6px; min-height: 2.9em;
    }}
    .yt-title:hover {{ color: {NAVY}; text-decoration: underline !important; }}
    .yt-meta {{ font-size: 0.72rem; color: {MUTED}; font-variant-numeric: tabular-nums; }}
    .yt-thumb {{
        display: flex; flex-direction: column; justify-content: space-between;
        aspect-ratio: 16 / 9; padding: 12px 14px;
    }}
    .yt-chip {{
        align-self: flex-start; font-size: 0.6rem; font-weight: 700;
        letter-spacing: 0.12em; color: rgba(255,255,255,0.85);
        border: 1px solid rgba(255,255,255,0.4); border-radius: 4px; padding: 2px 7px;
    }}
    .yt-brand {{ font-size: 1.3rem; font-weight: 800; color: white; }}
    .yt-tag {{ font-size: 0.7rem; font-weight: 600; color: rgba(255,255,255,0.8); margin-top: 2px; }}
    .yt-sub {{
        display: block; font-size: 0.72rem; font-weight: 500; color: {MUTED};
        line-height: 1.4; padding-top: 8px; border-top: 1px solid #F2F4F7;
    }}
    .yt-sub:hover {{ color: {NAVY}; text-decoration: underline !important; }}

    /* 액션 카드 */
    .act-card {{
        background: {BG_CARD}; border: 1px solid {LINE}; border-radius: 12px;
        padding: 16px 18px; margin-bottom: 10px;
    }}
    .act-prio {{
        display: inline-block; font-size: 0.62rem; font-weight: 800;
        letter-spacing: 0.1em; border-radius: 5px; padding: 3px 8px; margin-bottom: 8px;
    }}
    .prio-HIGH {{ background: #FEF1F2; color: #D63C48; }}
    .prio-MID {{ background: #FFF6E6; color: #B3730A; }}
    .prio-LOW {{ background: #F2F4F7; color: {MUTED}; }}
    .act-title {{ font-size: 0.95rem; font-weight: 800; color: {INK}; margin-bottom: 6px; }}
    .act-row {{ font-size: 0.8rem; color: #475467; line-height: 1.6; }}
    .act-row b {{ color: {NAVY}; }}

    hr.sec-divider {{ border: none; border-top: 1px solid {LINE}; margin: 1.8rem 0 1.4rem; }}
    </style>
    """,
    unsafe_allow_html=True,
)


def section_header(tag: str, title: str, desc: str):
    st.markdown(
        f'<div class="sec-tag">{tag}</div>'
        f'<div class="sec-title">{title}</div>'
        f'<div class="sec-desc">{desc}</div>',
        unsafe_allow_html=True,
    )


# 가로 막대 1개가 차지하는 높이 + 제목·축·여백에 필요한 고정분.
# 항목 수 × ROW_PX 만 잡으면 제목이 잘린다(실측) — CHROME_PX를 반드시 더한다.
# st.container(height=…)로 스크롤 박스를 씌우는 방법도 시도했으나, Plotly가
# 스크롤 컨테이너 안에서 폭을 0으로 측정해 resize 전까지 빈 화면이 된다(실측).
BAR_ROW_PX = 26
CHART_CHROME_PX = 110


def sub_header(no: str, title: str, desc: str = ""):
    """탭 내부 소제목 — 번호 + 제목 + 한 줄 설명으로 문서 위계를 만든다."""
    st.markdown(
        f'<div style="display:flex;align-items:baseline;gap:9px;margin:2px 0 9px;">'
        f'<span style="font-size:0.66rem;font-weight:800;color:{BRAND};'
        f'background:{BRAND_SOFT};border-radius:5px;padding:3px 8px;letter-spacing:.06em;">{no}</span>'
        f'<span style="font-size:0.98rem;font-weight:800;color:{INK};">{title}</span>'
        f'<span style="font-size:0.74rem;color:{FAINT};">{desc}</span></div>',
        unsafe_allow_html=True,
    )


def _crit_label(text: str) -> str:
    return (f'<div style="font-size:0.66rem;letter-spacing:.08em;color:{FAINT};'
            f'font-weight:700;margin-bottom:8px;">{text}</div>')


def criteria_list(title: str, items: list[tuple[str, str]], footer: str = "",
                  intro: tuple[str, str] | None = None) -> str:
    """AND 조건을 번호 매긴 목록으로 — 산문으로 쓰면 '셋 다 충족'이 안 보인다.

    items  = [(기준, 이유)] — 이유는 기준 아래 줄에 붙는다(길어도 읽힌다).
    intro  = (소제목, 본문 HTML) — 목록 앞에 두는 용어 정의.
    footer = 구분선 아래 보조 설명."""
    head = ""
    if intro:
        head = (_crit_label(intro[0])
                + f'<div style="color:{MUTED};line-height:1.65;margin-bottom:14px;">'
                  f'{intro[1]}</div>')
    rows = "".join(
        f'<div style="display:flex;gap:10px;margin-bottom:11px;line-height:1.6;">'
        f'<span style="color:{FAINT};min-width:13px;">{i}</span>'
        f'<div><b style="color:{INK};">{k}</b>'
        + (f'<div style="color:{MUTED};">{why}</div>' if why else "")
        + '</div></div>'
        for i, (k, why) in enumerate(items, 1))
    foot = (f'<div style="margin-top:12px;padding-top:10px;border-top:1px solid {LINE};'
            f'color:{MUTED};line-height:1.6;">{footer}</div>' if footer else "")
    return (f'<div style="font-size:0.78rem;">{head}{_crit_label(title)}{rows}{foot}</div>')


def _did_method_html() -> str:
    """③ 탭 하단 'DiD 계산 방식' — 절차·성립 조건·불성립 시 처리.

    임계값은 상수에서 읽는다 — 베이스라인·Z창 등을 바꾸면 설명도 따라간다."""
    def _step(no: int, title: str, formula: str, why: str) -> str:
        return (f'<div style="display:flex;gap:10px;margin-bottom:12px;line-height:1.6;">'
                f'<span style="color:{FAINT};min-width:13px;">{no}</span>'
                f'<div><b style="color:{INK};">{title}</b>'
                f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace;'
                f'font-size:0.72rem;background:{BG_PAGE};border:1px solid {LINE};'
                f'border-radius:6px;padding:6px 9px;margin:5px 0 4px;color:{INK};">{formula}</div>'
                f'<div style="color:{MUTED};">{why}</div></div></div>')

    steps = "".join([
        _step(1, "순유입을 강도로 환산",
              "순유입액 = Δ상장좌수 × NAV<br>유입강도 = 순유입액 ÷ 전주 순자산 × 100",
              "ETF는 자금이 들어오면 좌수가 늘고 빠지면 줄어듭니다(설정·환매). "
              "장내 개인 순매수는 누군가 판 것을 산 <b style=\"color:%s;\">손바뀜</b>이라 "
              "ETF 규모가 늘었다는 뜻이 아니지만, 좌수 증감은 신규 유입만 잡습니다.<br>"
              "금액을 <b style=\"color:%s;\">전주 순자산</b>으로 나눠 ‘자기 규모 대비 얼마나 "
              "들어왔나’로 바꿉니다.<br>"
              "투자자별 순매수(개인·외국인·기관)는 ‘누가 샀나’를 보는 다른 지표라 "
              "차트 툴팁에 함께 싣습니다." % (INK, INK)),
        _step(2, f"Δ처치군 — 집행 주가 이벤트 전 {D.BASELINE_WEEKS}주 평균보다 얼마나 높았나",
              f"Δ처치군 = 집행 주 유입강도 − 이벤트 시작 전 {D.BASELINE_WEEKS}주 평균 유입강도",
              f"이벤트 시작 전 {D.BASELINE_WEEKS}주(한 분기) 평균을 그 상품의 <b style=\"color:{INK};\">평소 수준(기준선)</b>으로 삼습니다. "
              "주간 순유입은 기관의 대규모 설정·환매 한 건으로도 크게 변동하므로, 여러 주의 평균을 기준으로 삼아 "
              "일시적 변동의 영향을 줄입니다."),
        _step(3, "Δ대조군 — 같은 주에 남들은 얼마나 늘었나",
              f"대조군 ETF별 Δ = 집행 주 유입강도 − 이벤트 시작 전 {D.BASELINE_WEEKS}주 평균 유입강도<br>"
              "Δ대조군 = 대조군 ETF별 Δ를 순자산 비중대로 평균",
              "대조군 ETF들의 Δ를 평균할 때 순자산이 큰 ETF일수록 비중을 크게 둡니다. "
              "규모가 작은 ETF는 적은 금액의 설정·환매에도 유입 비율이 크게 움직이므로, "
              "모든 ETF를 같은 비중으로 평균하면 소형 ETF의 일시적 변동이 대조군 결과를 좌우할 수 있습니다."),
        _step(4, "DiD — 둘의 차이가 캠페인 몫", "DiD = Δ처치군 − Δ대조군   (단위 %p)",
              "시장·테마 전체에 일어난 변화가 상쇄되고 처치군에만 있었던 차이가 남습니다."),
        _step(5, "0~100점 — 이 DiD가 평소보다 높은가",
              f"z = (집행 기간 평균 DiD − 이벤트 전 {D.BASELINE_WEEKS}주 DiD 평균) ÷ 표준오차<br>"
              f"표준오차 = 평소 변동폭 ÷ √집행주수<br>점수 = 100 ÷ (1 + e^−z)",
              "%p 값만으로는 큰지 작은지 알 수 없습니다. 그래서 이 상품의 "
              f'<b style="color:{INK};">평소 변동폭</b>과 견줍니다 — 마케팅이 없던 주에도 '
              f'DiD는 출렁이므로, 그 폭을 넘어야 효과라고 볼 수 있습니다.<br>'
              f'변동폭은 기준선과 같은 <b style="color:{INK};">이벤트 이전 {D.ZSCORE_WINDOW}주</b>의 '
              f"DiD로 잽니다(최소 {D.ZSCORE_MIN_HIST}주 필요). 집행 중인 주를 섞으면 효과가 기준선에 들어가 스스로 "
              f'지워집니다. <b style="color:{INK};">50점 = 평소와 같음</b>, 위로 갈수록 '
              "이례적으로 강한 반응입니다."),
    ])

    verdicts = "".join(
        f'<div style="display:grid;grid-template-columns:70px minmax(0,1fr);'
        f'column-gap:10px;margin-bottom:3px;">'
        f'<span style="color:{INK};">{k}</span><span style="color:{MUTED};">{v}</span></div>'
        for k, v in [
            ("양호", f"비율 {D.PRETREND_MAX:.2f} 이하 — 집행 전 DiD가 0 근처"),
            ("약함", f"비율 {D.PRETREND_MAX:.2f}~{D.PRETREND_MAX*2:.2f} — 쓰되 표시"),
            ("부적합", "그 이상 — 집행 전부터 벌어져 있어 효과와 추세를 못 가름"),
            ("검증 불가", f"집행 전 DiD {D.PRETREND_MIN_WEEKS}주 미만이거나 값이 아예 안 움직임"),
        ])

    return (
        f'<div style="font-size:0.78rem;">'
        + _crit_label("먼저 — 왜 유입액을 그대로 보지 않나")
        + f'<div style="color:{MUTED};line-height:1.65;margin-bottom:16px;">'
          f'캠페인 주에 자금이 늘었다고 그게 캠페인 덕이라 할 수 없습니다. 그 주에 '
          f'시장 전체가 좋았을 수도 있고, 그 테마가 뉴스로 뜬 것일 수도 있습니다.<br>'
          f'<b style="color:{INK};">이중차분(DiD)</b>은 마케팅하지 않은 비슷한 ETF들을 '
          f'대조군으로 두고, <b style="color:{INK};">양쪽 모두에 일어난 변화를 빼서</b> '
          f'캠페인 몫만 남깁니다.</div>'
        + _crit_label("계산 순서 — 다섯 단계") + steps
        + _crit_label("대조군은 어떻게 고르나 — 두 단계")
        + f'<div style="display:flex;gap:10px;margin-bottom:11px;line-height:1.6;">'
          f'<span style="color:{FAINT};min-width:13px;">1</span>'
          f'<div><b style="color:{INK};">후보 추리기 — 같은 종류의 경쟁 ETF</b>'
          f'<div style="color:{MUTED};">KRX 공식 분류의 <b style="color:{INK};">기초시장</b>(국내·해외)·'
          f'<b style="color:{INK};">기초자산</b>(주식·채권 등)·<b style="color:{INK};">추적배수</b>'
          f'(일반·레버리지·인버스)가 같고, 커버드콜·환헤지(H) 여부도 같은 비KODEX ETF만 후보로 둡니다. '
          f'그중 <b style="color:{INK};">기초지수가 똑같은 패시브 ETF</b>가 있으면 그것만 쓰고, '
          f'없으면 실제 구성종목이 {D.OVERLAP_MIN:.0f}% 이상 겹치는 ETF를 씁니다.'
          f'</div></div></div>'
        + f'<div style="display:flex;gap:10px;margin-bottom:11px;line-height:1.6;">'
          f'<span style="color:{FAINT};min-width:13px;">2</span>'
          f'<div><b style="color:{INK};">평행추세 검증 — 집행 전 DiD가 0 근처인가</b>'
          f'<div style="color:{MUTED};">DiD가 성립하려면 “마케팅이 없었다면 둘이 같은 방향으로 '
          f'움직였을 것”이 전제되어야 합니다. 구성종목이 비슷한지가 아니라, 이벤트 집행 '
          f'<b style="color:{INK};">이전</b> 구간의 DiD가 0 근처에서 안정적인지로 확인합니다 — '
          f'집행 전부터 앞서 있었다면 그 차이는 효과가 아니라 원래의 추세입니다.<br>'
          f'<b style="color:{INK};">비율 = |집행 전 DiD 평균| ÷ 표준편차</b>. DiD가 실제로 쓰는 '
          f'합산 대조군에 대해 재므로 검증 대상과 계산 대상이 같습니다.</div>'
          f'<div style="margin-top:6px;">{verdicts}</div></div></div>'
        + f'<div style="margin-top:12px;padding-top:10px;border-top:1px solid {LINE};'
          f'color:{MUTED};line-height:1.6;">대조군은 상품명 키워드가 아니라 '
          f'<b style="color:{INK};">KRX 공식 분류와 실제 구성종목</b>으로 고릅니다. 같은 ‘반도체’라도 '
          f'대형주 ETF와 장비 소부장 ETF는 구성종목 겹침이 10%대라 대조군이 될 수 없습니다. '
          f'해외 자산은 구성종목이 공시 API에 없어 일별 수익률 상관 {D.CORR_MIN:.2f} 이상으로 '
          f'대신합니다. 구성종목이 겹치거나 수익률이 같이 움직이더라도, 실제 등락 폭까지 비슷한 '
          f'상품만 씁니다. 액티브 ETF는 기초지수(벤치마크)가 같아도 운용이 다를 수 있어 '
          f'구성종목이나 수익률로 확인된 경우에만 씁니다. 개수 제한은 '
          f'없습니다 — 적합한 후보가 적으면 적은 대로 쓰고, 합산은 순자산 가중평균이라 '
          f'소형 종목의 출렁임이 눌립니다.</div>'
        + f'<div style="margin-top:18px;">'
        + _crit_label("측정이 안 되는 경우 — 점수 대신 사유를 표시")
        + f'<div style="line-height:1.6;color:{MUTED};">'
          f'<b style="color:{INK};">신규 상장</b> — 이벤트 집행 이전에 거래가 있었던 주가 '
          f'{D.MIN_BASELINE_ACTIVE}주 미만이면 측정하지 않습니다. 상장 전에는 좌수 자체가 '
          f'없어 베이스라인이 0이 되고, 상장 첫 주 유입이 통째로 ‘효과’로 잡혀 수백 %p '
          f'허수가 나옵니다.<br>'
          f'<b style="color:{INK};">대조군 없음</b> — Δ처치군만 제공하고 시장 효과가 제거되지 '
          f'않았음을 함께 표시합니다.<br>'
          f'<b style="color:{INK};">이력 부족</b> — 이벤트 이전 DiD가 '
          f'{D.ZSCORE_MIN_HIST}주 미만이면 점수 없이 DiD 원값만 보여줍니다. 표본이 그보다 '
          f'적으면 변동폭 추정이 흔들려 점수가 사실상 난수가 됩니다(실측: 참조 6주면 '
          f'반도체 점수 90점, 8주 이상이면 62~68점).</div></div>'
        + f'<div style="margin-top:18px;">'
        + _crit_label("알고 쓰는 한계")
        + f'<div style="line-height:1.6;color:{MUTED};">'
          f'<b style="color:{INK};">점수는 시장 국면을 탑니다.</b> 자금 흐름의 출렁임은 '
          f'주마다 다릅니다 — 전 종목 유입강도의 산포가 잔잔한 주 4.0%에서 요동치는 주 '
          f'28.9%까지 벌어지고(실측 24주), DiD 자체의 표준편차도 시기에 따라 1.6~1.7배 '
          f'차이 납니다. 점수는 <b>이벤트 이전</b> 구간의 변동폭을 분모로 쓰므로, '
          f'조용하던 시기가 기준이면 같은 크기의 유입도 높게, 요동치던 시기가 기준이면 '
          f'낮게 나옵니다. 어느 쪽으로 틀릴지는 미리 알 수 없습니다.<br>'
          f'<b style="color:{INK};">장기 이벤트는 첫 주만 잽니다.</b> 반년짜리 상시 '
          f'이벤트도 집행 시작 주 한 번으로 판정하므로 지속 효과는 담기지 않습니다.<br>'
          f'그래서 이 점수는 <b>판정이 아니라 우선순위 신호</b>로 쓰는 것이 맞습니다 — '
          f'평행추세 판정과 함께 읽어야 합니다.</div></div></div>')

def base_layout(fig: go.Figure, height: int = 380) -> go.Figure:
    """차트도 타이포와 같은 수준으로 다듬는다 — 옅은 그리드, 축 라벨 축소, 제목 정렬."""
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=44, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(family="Pretendard, -apple-system, sans-serif", size=12, color=MUTED),
        # y/yanchor를 명시하지 않으면 Plotly가 제목을 SVG 위쪽 밖으로 밀어 글자 윗부분이
        # 잘린다(실측: 차트 상단보다 9px 위에 그려짐). 상단에서 일정 비율로 못박는다.
        title=dict(x=0, xanchor="left", y=0.99, yanchor="top",
                   font=dict(size=14.5, color=INK, weight=800), pad=dict(b=10)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0,
                    font=dict(size=11.5), bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(showgrid=False, zeroline=False, showline=True, linecolor=LINE,
                   tickfont=dict(size=11, color=FAINT)),
        yaxis=dict(gridcolor="#F0F3F8", zeroline=False, griddash="dot",
                   tickfont=dict(size=11, color=FAINT)),
        hoverlabel=dict(bgcolor="white", bordercolor=LINE,
                        font=dict(family="Pretendard, sans-serif", size=12, color=INK)),
    )
    # title dict를 text 없이 넘기면 Plotly가 'undefined'를 그린다 —
    # 제목을 소제목으로 빼둔 차트(브랜드 검색량 트렌드)가 여기 해당했다.
    # 제목이 없으면 상단 여백도 함께 줄인다.
    if not fig.layout.title.text:
        fig.update_layout(title_text="", margin=dict(l=8, r=8, t=12, b=8))
    return fig


# ──────────────────────────────────────────────
# 데이터 로드
# ──────────────────────────────────────────────
@st.cache_data(ttl=1800)
def load_weekly_market(upto: str | None = None):
    """시장 지수·환율 — 30분 캐시. upto = 과거 주차 기준일(그 주 금요일).

    조회 실패분(stale)이 섞이면 호출부에서 캐시를 비운다. 실패 결과가 30분 동안
    남으면, 원인을 고쳐 배포해도 화면은 계속 대체값을 보여준다(실측 2026-10-24 환율).
    """
    return D.fetch_weekly_market(upto)


def _mtime(name: str) -> float:
    """배치 산출 JSON의 수정 시각 — 캐시 키로 써서 파일이 바뀌면 자동 무효화."""
    p = Path(__file__).parent / "data" / name
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data(ttl=3600)
def load_index_week(start: str, end: str) -> dict:
    """리포트 주(금→금) 코스피·코스닥 수익률 — 실패한 지수는 뺀다."""
    out = {}
    for label, code in (("코스피", "KOSPI"), ("코스닥", "KOSDAQ")):
        try:
            v = D.fetch_index_week(code, start, end)
        except Exception:
            v = None
        if v is not None:
            out[label] = v
    return out


@st.cache_data
def load_launch_niches(week: str, past: bool, *mtimes: float):
    """④-C 신규 ETF 출시 후보 — 배치 산출 4종(자금·국면·구성종목·시세)이 바뀌면 다시 계산.
    과거 주차면 그 주의 국면 보드와 그 주까지의 자금 흐름으로 계산한다."""
    root = Path(__file__).parent / "data"
    try:
        board = (week_signal(week, past) or {}).get("board", [])
        rosters = json.loads((root / "sector_universe.json").read_text()).get("sectors", [])
    except Exception:
        return [], {}
    flows = D.load_etf_flows() or {}
    if past:
        flows = D.flows_upto(flows, week)
    return D.launch_niche_review(board, flows, D._holdings(), rosters, D._price_returns())


@st.cache_data
def load_netbuy(mtime: float):
    """ETF 자금 유입 — 배치 실데이터(Δ상장좌수×NAV ÷ 순자산)가 있으면 그것을, 없으면 데모.

    mtime을 캐시 키로 받는다. 주간 배치는 data/만 커밋하므로 app.py가 그대로면
    배포본의 캐시가 폐기되지 않아 지난주 주차가 계속 보였다(실측: 홈이 7월 3주).
    """
    flows = D.load_etf_flows()
    if flows:
        df = D.real_netbuy_frame(flows)
        if len(df):
            return D.add_intensity(df), True
    return D.add_intensity(D.demo_netbuy_data()), False


@st.cache_data
def load_netbuy_upto(mtime: float, week: str):
    """과거 주차 보기 — 그 주까지의 자금 흐름. 순자산도 그 주 값으로 바꾼다."""
    flows = D.flows_upto(D.load_etf_flows() or {}, week)
    return D.add_intensity(D.real_netbuy_frame(flows))


def _hist_json(name: str) -> dict:
    return _load_json(name, _mtime(name))


def week_signal(week: str, past: bool) -> dict:
    """섹터 시그널 보드 — 과거 주차면 주차별 보관본(현재 공식으로 재계산한 것)."""
    if past:
        h = _hist_json("signal_board_history.json").get("weeks", {}).get(week)
        if h:
            return h
    return _hist_json("signal_board.json")


def week_channel(week: str, past: bool) -> dict:
    """채널 보드 — 과거 주차면 그 주 배치가 실제로 수집한 보관본."""
    if past:
        hw = _hist_json("channel_board_history.json").get("weeks", {})
        if week in hw:
            return hw[week]
        if hw:      # 보관 시작 전 주 — 가장 이른 보관본(화면이 '보관본 없음'을 알린다)
            return min(hw.values(), key=lambda x: x.get("asof", "9999"))
    return _hist_json("channel_board.json")


@st.cache_data
def load_theme_returns():
    return D.demo_theme_returns()


@st.cache_data(ttl=1800)
def _load_youtube_cached():
    # RSS가 한 번에 15건을 주고 코드가 받은 뒤 잘라내므로, 8로 두면 받아온 걸
    # 버리는 셈이다. 상한이 낮으면 발행량 상위 브랜드가 전부 8에서 붙어 순위가
    # 안 갈린다(실측: KODEX·TIGER·RISE 모두 8). 화면 카드 수와는 무관하다 —
    # 브랜드별 최신 1건 + 조회수 상위 8건으로 고정이라 표시량은 그대로다.
    return D.fetch_youtube(n_per_channel=15)


def load_youtube():
    """전 채널이 빈 결과는 캐시에 남기지 않는다.

    유튜브 RSS가 일시적으로 막히면 빈 dict가 30분 동안 캐시돼 화면이 계속
    비어 있었다(실측). 수집 실패는 30분 붙잡을 값이 아니므로 즉시 폐기하고
    한 번 더 시도한다."""
    y = _load_youtube_cached()
    if not any(y.values()):
        _load_youtube_cached.clear()
        y = _load_youtube_cached()
    return y


@st.cache_data(ttl=1800)
def load_issuer_news(end: dt.date | None = None):
    return D.fetch_issuer_news(n_per_issuer=3, end=end)


@st.cache_data(ttl=1800)
def load_blogs():
    return D.fetch_blogs(n_per_blog=6)


@st.cache_data(ttl=1800)
def load_partners():
    # RSS가 주는 최대치(15)까지 받는다 — ETF 게시물만 남기므로 창이 좁으면 거의 비어 버린다
    return D.fetch_partners(n_per_source=15)


@st.cache_data(ttl=3600)
def load_partner_news(end: dt.date | None = None):
    return D.fetch_partner_news(n_per_company=3, end=end)


@st.cache_data(ttl=3600)
def load_regulations(rule_sig: str = ""):
    # rule_sig는 캐시 키 전용 — 필터 규칙이 바뀌면 낡은 결과를 자동 폐기한다
    return D.fetch_regulations()


@st.cache_data(ttl=3600)
def load_regulation_news(end: dt.date | None = None):
    return D.fetch_regulation_news(end=end)


@st.cache_data(ttl=86400, show_spinner=False)
def _laws_cached(oc: str):
    laws, ok, why = D.fetch_laws(oc or None)
    if not ok:
        # 실패는 캐시하지 않는다 — 예전엔 실패한 빈 결과가 하루 동안 남아, 키를 넣어도
        # 다음 날까지 '불러오지 못했습니다'가 떴다. 예외는 st.cache_data가 저장하지 않는다.
        raise RuntimeError(why or "알 수 없는 오류")
    return laws


def load_laws() -> tuple[list[dict], str]:
    """(법령 목록, 실패 사유). LAW_OC는 Streamlit Secrets → 환경변수 순으로 찾는다."""
    try:
        oc = st.secrets.get("LAW_OC") or ""
    except Exception:      # 로컬에 secrets.toml이 없을 때
        oc = ""
    oc = oc or os.environ.get("LAW_OC", "")
    try:
        return _laws_cached(oc), ""
    except Exception as e:
        return [], str(e)


@st.cache_data
def _load_json(name: str, mtime: float):
    p = Path(__file__).parent / "data" / name
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except Exception:
        return {}


def load_sector_universe():
    """섹터 구성종목 (scripts/sector_universe.py 산출).
    배치를 다시 돌리면 mtime이 바뀌어 캐시가 자동으로 폐기된다."""
    return _load_json("sector_universe.json", _mtime("sector_universe.json"))


@st.cache_data
def load_theme_flows():
    return D.demo_theme_flows()


@st.cache_data(ttl=1800)
def load_news_mentions(end: dt.date | None = None):
    return D.fetch_news_mentions(end=end)


@st.cache_data(ttl=3600)
def load_theme_search(asof: dt.date | None = None):
    """테마 키워드별 주간 검색량 증감 (네이버 데이터랩, 키 미설정 시 데모)."""
    cid = csec = None
    try:
        cid = st.secrets.get("NAVER_CLIENT_ID")
        csec = st.secrets.get("NAVER_CLIENT_SECRET")
    except Exception:
        pass
    return D.fetch_theme_search(cid, csec, asof=asof)


@st.cache_data(ttl=3600)
def load_datalab(brands_sig: tuple = (), asof: dt.date | None = None):
    # brands_sig는 캐시 키 전용 — 브랜드 목록이 바뀌면 낡은 캐시를 자동 무효화한다
    cid = csec = None
    try:
        cid = st.secrets.get("NAVER_CLIENT_ID")
        csec = st.secrets.get("NAVER_CLIENT_SECRET")
    except Exception:
        pass
    return D.fetch_datalab(cid, csec, asof=asof)


# ──────────────────────────────────────────────
# 사이드바
# ──────────────────────────────────────────────
with st.sidebar:
    st.markdown(
        '<div class="sec-tag">ANALYSIS SETTINGS</div>'
        '<div style="font-size:1.05rem;font-weight:800;margin-bottom:4px;">분석 설정</div>',
        unsafe_allow_html=True,
    )
    netbuy_df, netbuy_live = load_netbuy(_mtime("etf_flows.json"))
    # 상장 직후 종목은 주차 없이 유니버스에만 실린다 — 주차 선택지에서 뺀다
    weeks = [w for w in dict.fromkeys(netbuy_df["주차"]) if isinstance(w, str)]
    sel_week = st.selectbox("분석 주차", weeks[1:][::-1], index=0)

    st.markdown("---")
    up = st.file_uploader("순매수 엑셀 업로드", type=["xlsx"], help="컬럼: 주차·종목명·테마·운용사·순매수액·순자산")
    if up is not None:
        try:
            netbuy_df = D.add_intensity(pd.read_excel(up))
            weeks = [w for w in dict.fromkeys(netbuy_df["주차"]) if isinstance(w, str)]
            netbuy_live = True
            st.success("업로드 데이터로 분석합니다.")
        except Exception as e:
            st.error(f"파일 형식 오류: {e}")
    elif netbuy_live:
        st.caption(f"한국거래소 통계정보 · 순유입(설정·환매) 기준 · {netbuy_df['종목명'].nunique()}개 ETF")
    else:
        st.caption("미업로드 시 데모 데이터로 동작합니다.")

# ── 과거 주차 보기 — 분석 주차를 과거로 고르면 모든 탭이 그 주 기준으로 계산한다.
# 배치 산출물(국면 보드·채널 보드·자금 흐름)은 주차별 보관본을, 실시간 출처(뉴스·블로그·
# 유튜브·검색량·규제·지수)는 그 주까지 게시된 것만 쓴다. '오늘'도 그 주 토요일로 둔다.
_FLOWS_RAW = D.load_etf_flows() or {}
LATEST_WEEK = weeks[-1] if weeks else sel_week
PAST = bool(netbuy_live and up is None and _FLOWS_RAW and sel_week != LATEST_WEEK)
ASOF_FRI = D.week_friday(sel_week, _FLOWS_RAW.get("asof", "")) if PAST else None
PAST = PAST and ASOF_FRI is not None
TODAY = ASOF_FRI + dt.timedelta(days=1) if PAST else dt.date.today()
TODAY_ISO = TODAY.isoformat()
if PAST:
    netbuy_df = load_netbuy_upto(_mtime("etf_flows.json"), sel_week)
    weeks = [w for w in dict.fromkeys(netbuy_df["주차"]) if isinstance(w, str)]
FLOWS = D.flows_upto(_FLOWS_RAW, sel_week) if PAST else _FLOWS_RAW
NEWS_END = ASOF_FRI if PAST else None          # 구글 뉴스 기간 검색의 끝
LAB_ASOF = ASOF_FRI + dt.timedelta(days=3) if PAST else None   # 데이터랩 — 그 주(월~일)까지


def upto(items, key: str = "date"):
    """과거 주차면 그날(TODAY)까지 게시된 항목만. 날짜가 없는 항목은 뺀다."""
    if not PAST:
        return items
    if isinstance(items, dict):
        return {k: upto(v, key) for k, v in items.items()}
    return [x for x in items if str(x.get(key) or "")[:10] and str(x.get(key))[:10] <= TODAY_ISO]

# ──────────────────────────────────────────────
# 공용 계산
# ──────────────────────────────────────────────
w_idx = weeks.index(sel_week)
prev_week = weeks[w_idx - 1] if w_idx > 0 else None
wk = netbuy_df[netbuy_df["주차"] == sel_week].dropna(subset=["매수강도"])

theme_ret = load_theme_returns()
this_ret = theme_ret[theme_ret["주차"] == sel_week].set_index("테마")["수익률"]
prev_ret = theme_ret[theme_ret["주차"] == prev_week].set_index("테마")["수익률"] if prev_week else this_ret
theme_flow = (
    wk.groupby("테마")
    .agg(순매수합=("순매수액", "sum"), 평균강도=("매수강도", "mean"), 종목수=("종목명", "count"))
    .round(2)
)
theme_tbl = theme_flow.join(this_ret.rename("수익률")).reset_index()
theme_tbl["전주수익률"] = theme_tbl["테마"].map(prev_ret).round(2)
theme_tbl["모멘텀"] = (theme_tbl["테마"].map(this_ret) - theme_tbl["테마"].map(prev_ret)).round(2)
theme_tbl["점수"] = theme_tbl["수익률"] + theme_tbl["모멘텀"]


def flow_state(prev: float, this: float) -> str:
    """전주→금주 수익률 흐름을 사람이 읽는 상태 라벨로."""
    if prev < 0 <= this:
        return "상승 전환"
    if this < 0 <= prev:
        return "하락 전환"
    if this >= 0:
        return "가속" if this > prev else "상승 둔화"
    return "낙폭 축소" if this > prev else "낙폭 확대"


def universe_frame(df: pd.DataFrame) -> pd.DataFrame | None:
    """실데이터 유니버스(종목명·테마·기초시장·운용사 + 순자산·기초지수). 데모면 None.

    순자산은 did_verified의 대조군 가중평균에 쓰인다 — 예전엔 이 열이 빠져
    weights가 항상 None이 됐고, 화면이 '순자산 가중평균'이라 말하면서 실제로는
    단순평균을 내고 있었다(실측 2026-08-08). 기초지수는 대조군 정밀 매칭용."""
    cols = {"종목명", "테마", "기초시장", "운용사"}
    if cols.issubset(df.columns):
        extra = [c for c in ("순자산", "기초지수") if c in df.columns]
        return df[list(cols) + extra].drop_duplicates(subset=["종목명"])
    return None


def kodex_list(df: pd.DataFrame) -> list[str]:
    uni = universe_frame(df)
    if uni is not None:
        return sorted(uni[uni["운용사"] == "KODEX"]["종목명"].unique())
    return D.kodex_etfs()


# ── ②·③·④가 공유하는 분석 파이프라인 ───────────────────────────────
# 탭마다 따로 계산하면 같은 캠페인이 탭마다 다른 숫자로 나온다.
# (실측: ③은 상품 5종인데 ④는 같은 상품을 채널 수만큼 세어 5'건' — 그중
#  2개 상품의 중복이었고, 이벤트 보드를 안 읽어 3개 상품은 아예 빠졌다.)
# 개선을 한 탭에만 반영하는 사고를 막으려면 진입점이 하나여야 한다.

def kodex_campaigns(ch_data: dict, youtube: dict, blogs: dict,
                    netbuy_df: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """②에서 감지된 KODEX 마케팅 → (전체 이벤트, 캠페인 상품별 1건).

    배너·유튜브·블로그에 더해 이벤트 보드까지 넣는다 — 이벤트는 집행 기간이
    고지돼 있어 개입 시점을 추정이 아니라 사실로 정할 수 있다."""
    banners = [dict(b, date=ch_data.get("asof", ""))
               for br in ch_data.get("brands", []) if br.get("브랜드") == "KODEX"
               for b in br.get("배너", [])]
    board = next((b.get("이벤트목록", []) for b in ch_data.get("brands", [])
                  if b.get("브랜드") == "KODEX"), [])
    events = D.detect_marketing_events(
        banners, youtube.get("KODEX", []), blogs.get("KODEX", []),
        universe=kodex_list(netbuy_df), events_board=board)
    campaigns = D.dedupe_campaigns([e for e in events if e["유형"] in D.CAMPAIGN_TYPES])
    return events, campaigns


def did_verified(netbuy_df: pd.DataFrame, uni, treat: str, week: str):
    """대조군을 합쳐 DiD 산출 → (진단표, 채택 대조군, 점수, 평행추세).

    평행추세는 개별 후보의 상관이 아니라 '합산 대조군 대비 사전 추세'로 본다.
    DiD가 실제로 쓰는 대상(순자산 가중 합산)에 대해 검증해야 검증과 계산이 맞는다.
    진단표의 상관은 후보별 참고 지표로 남긴다."""
    diag = D.control_diagnostics(netbuy_df, treat, D.control_group(treat, uni), week)
    controls = D.select_controls(diag)
    weights = (uni.drop_duplicates("종목명").set_index("종목명")["순자산"].to_dict()
               if uni is not None and "순자산" in uni.columns else None)
    series = D.did_series(netbuy_df, treat, controls, weights=weights)
    return diag, controls, D.did_score(series, week), D.pretrend_check(series, week)


youtube = load_youtube()
if PAST:
    # RSS는 채널당 최근 15개뿐이라 지난 주 영상은 실시간 목록에 없다 — 주간 배치가
    # 모아 둔 보관본(youtube_archive.json)과 합쳐 그 주까지 올라온 것만 남긴다.
    _yt = {b: list(v) for b, v in _hist_json("youtube_archive.json").get("brands", {}).items()}
    for _b, _vs in youtube.items():
        _have = {v.get("url") for v in _yt.setdefault(_b, [])}
        _yt[_b] += [v for v in _vs if v.get("url") not in _have]
    youtube = {b: sorted(upto(vs, "published"), key=lambda v: v.get("published", ""), reverse=True)
               for b, vs in _yt.items()}
blogs = upto(load_blogs())
datalab_df, datalab_live = load_datalab(tuple(D.DATALAB_GROUPS), LAB_ASOF)

# ── 탭 공통 분석 — 홈·③·④가 같은 값을 말하도록 한 곳에서 계산한다.
# 탭마다 따로 구하면 홈은 "태동 5개가 선점 대상", 리포트는 "착수 1건"처럼
# 같은 주에 서로 다른 결론을 내놓는다(실측).
SIGNAL = week_signal(sel_week, PAST)
BOARD = SIGNAL.get("board", [])
CHANNEL = week_channel(sel_week, PAST)

_ALL_EVENTS, CAMPAIGNS = kodex_campaigns(CHANNEL, youtube, blogs, netbuy_df)
# 리워드를 건 판촉만 따로 — 블로그 소개 글과 매수 이벤트를 같은 칸에 세지 않는다
EVENTS_LIVE = [c for c in CAMPAIGNS if c["유형"] == D.EVENT]
_UNI = universe_frame(netbuy_df)
_AUM = (netbuy_df.drop_duplicates("종목명").set_index("종목명")["순자산"].to_dict()
        if "순자산" in netbuy_df.columns else {})
_MARKETED = {D._norm_etf(n) for n in D.marketed_kodex(_ALL_EVENTS)}


def _marketed_now(kodex_field: str) -> bool:
    """섹터에 매핑된 KODEX 상품 중 하나라도 집행 중인가 (복수 표기 대응)."""
    for nm in re.split(r"[·,/]", kodex_field or ""):
        nm = nm.strip()
        if not nm:
            continue
        key = D._norm_etf(nm if nm.startswith("KODEX") else f"KODEX {nm}")
        if any(key and key in m for m in _MARKETED):
            return True
    return False


def _aum_now(kodex_field: str):
    tot, hit = 0.0, False
    for nm in re.split(r"[·,/]", kodex_field or ""):
        nm = nm.strip()
        if not nm:
            continue
        key = D._norm_etf(nm if nm.startswith("KODEX") else f"KODEX {nm}")
        for k, v in _AUM.items():
            if D._norm_etf(k) == key and v is not None:
                tot += float(v); hit = True
                break
    return tot if hit else None


_TV = {e["종목명"]: e.get("거래대금20일억")
       for e in FLOWS.get("etfs", [])}


def _tv_now(kodex_field: str):
    """섹터에 매핑된 KODEX 상품의 20거래일 평균 거래대금(억) 합. 없으면 None."""
    tot, hit = 0.0, False
    for nm in re.split(r"[·,/]", kodex_field or ""):
        nm = nm.strip()
        if not nm:
            continue
        key = D._norm_etf(nm if nm.startswith("KODEX") else f"KODEX {nm}")
        for k, v in _TV.items():
            if D._norm_etf(k) == key and v is not None:
                tot += float(v); hit = True
                break
    return tot if hit else None


# ④-A 확산기 섹터 마케팅 후보 — 홈 요약과 리포트가 같은 목록을 쓴다
EXPANSION_CANDS, EXPANSION_DROPPED = D.expansion_marketing_candidates(
    BOARD, _marketed_now, _aum_now, _tv_now)
EXPANSION_NEW = [c for c in EXPANSION_CANDS if not c["집행중"]]   # 아직 안 밀고 있는 곳

# ──────────────────────────────────────────────
# 헤더 + 지수 스트립 (2줄)
# ──────────────────────────────────────────────
_meta = [
    ("시장·수급", SIGNAL.get("asof", "—")),
    ("ETF 자금", (ASOF_FRI.isoformat() if PAST else FLOWS.get("asof")) or "—"),
    ("채널", CHANNEL.get("asof", "—")),
]
st.markdown(
    '<div class="apphead"><div>'
    '<div class="agent-overline">MARKETING INTELLIGENCE · WEEKLY MONITOR</div>'
    '<div class="agent-title">KODEX ETF 마케팅 AI Agent</div>'
    '<div class="agent-sub">시장 트렌드 → 채널 모니터링 → 마케팅 효과 측정(DiD) → 주간 리포트 → 규제 동향</div>'
    '</div><div class="head-meta">'
    + "".join(f'<div class="hm-item"><div class="hm-k">{k}</div>'
              f'<div class="hm-v">{v}</div></div>' for k, v in _meta)
    + (f'<div class="hm-item"><div class="hm-k">데이터</div>'
       f'<div class="hm-v">과거 주차 · {sel_week}</div></div>' if PAST else
       f'<div class="hm-item"><div class="hm-k">데이터</div>'
       f'<div class="hm-v"><span class="hm-dot"></span>실시간 연동</div></div>')
    + '</div></div>',
    unsafe_allow_html=True,
)
if PAST:
    st.info(f"**{sel_week}({ASOF_FRI:%m/%d}) 기준으로 보고 있습니다.** 시장 국면·채널·자금 흐름은 "
            "그 주 데이터, 뉴스·블로그·유튜브·검색량은 그 주까지 올라온 것만 씁니다. "
            "블로그·판매채널 게시물은 최근 글 위주로 조회돼 오래된 주일수록 적게 나옵니다. "
            "구성종목·거래대금·법령 현황은 현재 기준입니다.")
    _miss = [n for n, d in (("섹터 국면 보드", SIGNAL), ("채널 보드", CHANNEL))
             if d.get("asof") and d.get("asof") > (ASOF_FRI + dt.timedelta(days=2)).isoformat()]
    if _miss:
        st.warning(f"{'·'.join(_miss)}는 이 주의 보관본이 없어 최신 수집분을 보여줍니다.")


st.write("")

# ══════════════════════════════════════════════
# 탭 구조 — 모니터링이 먼저, 효과 측정(DiD)은 그 뒤
# ══════════════════════════════════════════════
tab_home, tab_trend, tab_channel, tab_did, tab_report, tab_reg = st.tabs(
    ["홈", "① 시장 트렌드", "② 채널 모니터링", "③ 마케팅 효과 측정", "④ 주간 리포트", "⑤ 규제 동향"]
)

# ──────────────────────────────────────────────
# 홈 — 금주 요약 KPI
# ──────────────────────────────────────────────
with tab_home:
    st.write("")
    section_header("HOME", f"{sel_week} 요약", "이번 주 시장과 KODEX 마케팅의 상태를 한 화면에")
    st.write("")

    # ── 실데이터 (시그널 보드 · 순매수 · 캠페인)
    _hb = SIGNAL
    _hrows = _hb.get("board", [])
    from collections import Counter as _HC
    _hstage = dict(_HC(r.get("단계", "관망") for r in _hrows))
    _hdec = _hstage.get("쇠퇴기", 0)
    _hn = len(_hrows) or 1
    _hbench = _hb.get("벤치주간수익률")
    _hret = sorted([r for r in _hrows if r.get("주간수익률") is not None],
                   key=lambda r: r["주간수익률"])
    _hup = _hret[-1] if _hret else None
    _hdn = _hret[0] if _hret else None
    _hemerge = [r["섹터"] for r in _hrows if r.get("단계") == "태동기"]

    # ── 주간 종합 리드 — ④ 리포트와 같은 판정을 쓴다.
    # 예전에는 태동 섹터를 전부 나열하고 "선점 콘텐츠 검토 대상"이라고 했는데,
    # 리포트는 같은 주에 "착수 1건, 나머지 규모 미달"이라고 판정했다.
    # 홈에서 5개라고 본 사람이 리포트에서 1개를 보면 어느 쪽을 믿어야 할지 모른다.
    #
    # 쇠퇴 개수를 앞세우지 않는다 — 마케터가 소재를 붙일 곳은 태동·확산·과열이고,
    # 쇠퇴 몇 개인지는 바로 아래 '마케팅 사정권' 카드에 이미 있다.
    # 형식은 서술형 두 문장 — 앞줄은 이번 주 시장, 뒷줄은 우리 마케팅 상태.
    _hact_n = sum(_hstage.get(s, 0) for s in ("태동기", "확산기", "과열기"))
    _hmix = " · ".join(f'{s[:2]} {_hstage[s]}' for s in ("태동기", "확산기", "과열기")
                       if _hstage.get(s))

    # ── 스냅샷은 아래 카드가 못 하는 일만 한다.
    # 예전에는 코스피·코스닥·최고 섹터·사정권을 문장으로 늘어놨는데, 넷 다
    # 바로 아래 시장 현황 스트립과 KPI 카드에 그대로 다시 나온다. 숫자 8개 중
    # 6개가 두 번째 등장이라 정작 고유한 정보(이번 주 액션)가 묻혔다.
    # 시장 숫자는 카드에 맡기고 여기서는 판단과 근거만 말한다.
    _p = (f'이벤트 <b>{len(EVENTS_LIVE)}종</b>을 집행 중이고, ' if EVENTS_LIVE
          else "현재 진행 중인 이벤트는 없고, ")
    if EXPANSION_NEW:
        _top = EXPANSION_NEW[0]
        _names = ", ".join(c["섹터"] for c in EXPANSION_NEW)
        _line1 = f'{_p}이번 주 마케팅 후보는 <b>{_names}</b>입니다.'
        _line2 = (f'확산기이면서 KODEX 상품 순자산이 {D.AUM_MARKETABLE:,.0f}억을 넘는 섹터로, '
                  f'거래대금 1위는 {_top["kodex"]}입니다.')
    elif EXPANSION_CANDS:
        _line1 = f'{_p}확산기 후보 섹터는 모두 이미 마케팅 중입니다.'
        _line2 = ""
    else:
        _line1 = (f'{_p}확산기 섹터 중 KODEX 상품 순자산이 {D.AUM_MARKETABLE:,.0f}억을 넘는 곳이 없어 '
                  f'새 마케팅 후보는 없습니다.')
        _line2 = ""

    # 배치가 실패해도 화면은 옛 데이터로 멀쩡해 보인다 — 날짜가 뒤처지면 알린다.
    # (실측 2026-08-07: etf_batch가 죽어 보드가 7월 5주에 멈춘 채 갱신된 것처럼 보였다)
    # 그 주 데이터는 토요일 배치(KRX가 금요일 시세를 토요일 오전에 공개 → 로컬 10:00,
    # 예비 GitHub 14:00 KST) 뒤에야 생긴다 — 토요일 15:00 전까지는 지난주를 기대한다.
    # 배포 서버는 UTC라 한국 시간으로 잰다.
    _now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))) - dt.timedelta(hours=15)
    _today = _now.date()   # 15시간 당겨 '토 15:00'을 '토 00:00'처럼 다룬다
    _last_fri = _today - dt.timedelta(days=(_today.weekday() - 4) % 7 or 7)
    _want_week = f"{_last_fri.month}월 {(_last_fri.day - 1) // 7 + 1}주"
    if not PAST and weeks and weeks[-1] != _want_week:
        st.warning(
            f"데이터가 최신 주가 아닙니다 — 마지막 수집 **{weeks[-1]}**, "
            f"기대 **{_want_week}** (~{_last_fri}). 주간 배치가 실패했을 수 있습니다.")

    st.markdown(
        f'<div class="home-lead"><div class="hl-k">WEEKLY SNAPSHOT · {sel_week}</div>'
        f'<div class="hl-t">{_line1}' + (f'<br>{_line2}' if _line2 else "") + '</div></div>',
        unsafe_allow_html=True)
    st.write("")

    # ── 시장 지수 — 전일 대비를 앞에, 주간 누적을 보조로 (같은 응답에서 둘 다 계산됨)
    _cells = ""
    _mkt = load_weekly_market(ASOF_FRI.isoformat() if PAST else None)
    if any(m.get("stale") for m in _mkt):
        load_weekly_market.clear()      # 실패분은 다음 실행에서 다시 조회
    for m in _mkt:
        if m.get("stale"):
            # 조회 실패 — 고정된 대체값을 실시간처럼 보여주면 틀린 숫자를 믿게 된다
            _cells += (
                f'<div class="mkt-cell"><div class="mkt-n">{m["name"]}</div>'
                f'<div class="mkt-v" style="color:{FAINT};">—</div>'
                f'<div class="mkt-s" style="color:{FAINT};">조회 실패</div></div>')
            continue
        _d, _w = m.get("daily", 0.0), m["weekly"]
        _cells += (
            f'<div class="mkt-cell"><div class="mkt-n">{m["name"]}</div>'
            # 지수값이 주인공, 전일 등락률은 그 옆에 붙는 수식어
            f'<div class="mkt-v">{m["level"]}'
            f'<span class="mkt-d" style="color:{RED if _d >= 0 else COOL};">{_d:+.2f}%</span></div>'
            f'<div class="mkt-s">주간 '
            f'<span style="color:{RED if _w >= 0 else COOL};font-weight:700;">{_w:+.1f}%</span>'
            f'</div></div>')
    st.markdown(
        f'<div style="font-size:0.7rem;color:{FAINT};font-weight:600;letter-spacing:.06em;'
        f'margin-bottom:6px;">' + (f'시장 현황 · {ASOF_FRI:%m/%d} 종가' if PAST else '시장 현황 · 30분마다 갱신') + '</div>'
        f'<div class="mkt-strip">{_cells}</div>', unsafe_allow_html=True)
    st.write("")

    # ── KPI — 이번 주 주목할 것 하나를 주인공으로
    _top_flow = wk.nlargest(1, "매수강도").iloc[0] if len(wk) else None
    _yt_week = sum(1 for vs in youtube.values() for v in vs
                   if v.get("published", "") >= (TODAY - dt.timedelta(days=7)).isoformat())

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    # 주인공 — 과열/쇠퇴 국면 요약 (판정의 핵심)
    _hot = [r["섹터"] for r in _hrows if r.get("단계") == "과열기"]
    k1.markdown(
        # 마케터가 소재를 붙일 수 있는 국면을 앞에 — 쇠퇴 개수는 보조로 내린다
        f'<div class="kpi2 lead"><div class="k">마케팅 사정권 · 01</div>'
        f'<div class="v">{_hact_n} / {_hn}</div>'
        f'<div class="s">태동 {_hstage.get("태동기",0)} · 확산 {_hstage.get("확산기",0)} · '
        f'과열 {_hstage.get("과열기",0)}{" (" + ", ".join(_hot) + ")" if _hot else ""}'
        f'<br>쇠퇴 {_hdec}</div></div>',
        unsafe_allow_html=True)
    if _hup is not None:
        k2.markdown(
            f'<div class="kpi2"><div class="k">주간 최고 섹터 · 01</div>'
            f'<div class="v">{_hup["섹터"]}</div>'
            f'<div class="s" style="color:{RED};font-weight:700;">{_hup["주간수익률"]:+.1f}%</div></div>',
            unsafe_allow_html=True)
    if _top_flow is not None:
        _fi = _top_flow["매수강도"]
        _fnote = "신규상장 유입" if _fi >= 40 else f"매수강도 {_fi:+.2f}%"
        k3.markdown(
            f'<div class="kpi2"><div class="k">개인 순매수 1위 · 03</div>'
            f'<div class="v" style="font-size:0.98rem;">{_top_flow["종목명"]}</div>'
            f'<div class="s">{_fnote}</div></div>', unsafe_allow_html=True)
    k4.markdown(
        f'<div class="kpi2"><div class="k">브랜드 신규 영상 · 02</div>'
        f'<div class="v">{_yt_week}건</div>'
        f'<div class="s">{len(D.ISSUERS)}개 브랜드 · 최근 7일</div></div>', unsafe_allow_html=True)
    st.write("")

    # ── 워크플로 — 카드로 두면 시장 현황과 같은 위계로 읽혀 이번 주 상황을 가린다.
    # 탭 구성 안내는 매주 바뀌지 않는 정보이므로 데이터 출처와 함께 각주로 내린다.
    st.write("")
    _tabs_info = [
        ("①", "시장 트렌드", "섹터 국면·수익률·검색량으로 방향 진단"),
        ("②", "채널 모니터링", "점유율 상위 10개 브랜드 배너·유튜브·블로그로 경쟁 마케팅 감지"),
        ("③", "마케팅 효과 측정", "감지된 캠페인의 자금 유입 효과를 DiD로 검증"),
        ("④", "주간 리포트", "종합 브리핑·다음 주 액션 도출"),
        ("⑤", "규제 동향", "금융위 발표·법령 시행일 점검"),
    ]
    st.markdown(
        f'<div style="font-size:0.7rem;color:{FAINT};font-weight:700;letter-spacing:.06em;'
        f'margin-bottom:7px;">탭 구성</div>'
        + "".join(
            f'<div style="font-size:0.8rem;color:{INK};line-height:1.9;">'
            f'<b>{no} {nm}</b>'
            f'<span style="color:{MUTED};"> — {ds}</span></div>'
            for no, nm, ds in _tabs_info),
        unsafe_allow_html=True)

# ──────────────────────────────────────────────
# ① 시장 트렌드
# ──────────────────────────────────────────────
with tab_trend:
    st.write("")
    section_header("STEP 1 · MONITOR", "시장 트렌드", "섹터 단계 진단·테마 수익률·검색량으로 시장이 어디로 움직이는지 파악합니다.")
    st.write("")

    sub_header("01", "진단 프레임", "테마 수명주기 4단계와 단계별 마케터 행동")

    # ── 테마 단계 진단 배너 — 단계 정의(수급·주가·검색량) + 단계별 마케터 행동
    cycle_svg = (
        '<svg viewBox="0 0 760 224" style="width:100%;max-width:920px;display:block;margin:6px auto 0;">'
        # 축 (세로 = 테마 관심도·주가)
        '<line x1="30" y1="12" x2="30" y2="118" stroke="#98A2B3" stroke-width="1.2"/>'
        '<path d="M 30 10 l -4 8 l 8 0 z" fill="#98A2B3"/>'
        '<line x1="30" y1="118" x2="744" y2="118" stroke="#98A2B3" stroke-width="1.2"/>'
        '<path d="M 746 118 l -8 -4 l 0 8 z" fill="#98A2B3"/>'
        '<text x="16" y="66" font-size="10" fill="#667085" transform="rotate(-90 16 66)" text-anchor="middle">테마 관심도</text>'
        '<text x="742" y="132" font-size="10" fill="#667085" text-anchor="end">시간</text>'
        # 단계 구분선
        '<line x1="210" y1="14" x2="210" y2="118" stroke="#E4E7EC" stroke-dasharray="4 4"/>'
        '<line x1="420" y1="14" x2="420" y2="118" stroke="#E4E7EC" stroke-dasharray="4 4"/>'
        '<line x1="560" y1="14" x2="560" y2="118" stroke="#E4E7EC" stroke-dasharray="4 4"/>'
        # 관심도·주가 곡선 — 4색 구간 (시그널 보드 진단 색과 동일)
        '<path d="M 40 108 C 100 104, 155 90, 210 70" fill="none" stroke="#6E4CA6" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M 210 70 C 280 44, 350 24, 420 20" fill="none" stroke="#2E7D5B" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M 420 20 C 470 18, 520 34, 560 54" fill="none" stroke="#D0342C" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M 560 54 C 610 76, 680 98, 740 108" fill="none" stroke="#5B6478" stroke-width="5" stroke-linecap="round"/>'
        # 단계명
        '<text x="120" y="142" text-anchor="middle" font-size="13.5" font-weight="800" fill="#6E4CA6">01 태동기</text>'
        '<text x="315" y="142" text-anchor="middle" font-size="13.5" font-weight="800" fill="#2E7D5B">02 확산기</text>'
        '<text x="490" y="142" text-anchor="middle" font-size="13.5" font-weight="800" fill="#D0342C">03 과열기</text>'
        '<text x="650" y="142" text-anchor="middle" font-size="13.5" font-weight="800" fill="#5B6478">04 쇠퇴기</text>'
        # 단계 정의 — 수급 / 주가·검색량
        '<text x="120" y="160" text-anchor="middle" font-size="10" fill="#667085">외국인·기관 유입 · 개인 잠잠</text>'
        '<text x="120" y="174" text-anchor="middle" font-size="10" fill="#667085">주가 바닥권 · 검색량 낮음</text>'
        '<text x="315" y="160" text-anchor="middle" font-size="10" fill="#667085">개인 매수 본격 유입</text>'
        '<text x="315" y="174" text-anchor="middle" font-size="10" fill="#667085">주가 상승 · 검색량 급증</text>'
        '<text x="490" y="160" text-anchor="middle" font-size="10" fill="#667085">외국인·기관 매도 전환</text>'
        '<text x="490" y="174" text-anchor="middle" font-size="10" fill="#667085">주가 고점권 · 검색량 정점</text>'
        '<text x="650" y="160" text-anchor="middle" font-size="10" fill="#667085">매수 주체 소멸</text>'
        '<text x="650" y="174" text-anchor="middle" font-size="10" fill="#667085">주가 하락 · 검색량 감소</text>'
        # 마케터 행동 (볼드)
        '<text x="120" y="196" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">콘텐츠 기획 착수 · 소재 선점</text>'
        '<text x="120" y="211" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">관련 ETF 라인업 점검</text>'
        '<text x="315" y="196" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">광고 · 콘텐츠 집중 집행</text>'
        '<text x="315" y="211" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">푸시 상품 전면 배치</text>'
        '<text x="490" y="196" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">마케팅 수확 지속 (수요 정점)</text>'
        '<text x="490" y="211" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">적립식 · 분산 소구 병행</text>'
        '<text x="650" y="196" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">노출 최소화</text>'
        '<text x="650" y="211" text-anchor="middle" font-size="11" font-weight="800" fill="#141B2D">수급 재유입 모니터링</text>'
        "</svg>"
    )
    st.markdown(
        f'<div class="card">'
        f'<div style="font-size:0.84rem;color:{MUTED};line-height:1.7;">'
        f'테마에는 수명주기가 있고, <b style="color:{NAVY};">단계마다 마케터가 해야 할 행동이 다릅니다.</b> '
        f'아래 시그널 보드가 각 테마의 현재 단계를 매주 진단합니다.</div>'
        f"{cycle_svg}</div>",
        unsafe_allow_html=True,
    )
    st.write("")

    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    # 보드를 먼저 읽는다 — 섹터 수를 소제목에 쓰려면 개수가 먼저 있어야 한다.
    # 하드코딩하면 유니버스가 늘 때 소제목과 배지 합계가 어긋난다(22 vs 26).
    sb = SIGNAL
    rows_all = sb.get("board", [])
    sub_header("02", "섹터 시그널 보드",
               f"{len(rows_all)}개 섹터의 현재 단계 판정 — 주 1회 갱신"
               if rows_all else "섹터별 현재 단계 판정 — 주 1회 갱신")

    # 단계별 색·행동 — 시그널 보드와 섹터 유니버스가 같은 팔레트를 쓰도록 탭 상단에 둔다
    STAGE_META = {
        "태동기": ("#6E4CA6", "#F3EFFA", "콘텐츠 기획 착수 · 소재 선점"),
        "확산기": ("#2E7D5B", "#EAF7EF", "광고·콘텐츠 집중 집행"),
        "과열기": (RED, "#FDECEB", "수확 지속 + 적립식·분산 소구 병행"),
        "쇠퇴기": (MUTED, "#F2F4F7", "집행 축소 · 재매집 신호만 관찰"),
        "관망": (FAINT, "#F7F9FC", "판정 유보 (이력 부족)"),
    }

    # ── 섹터 시그널 보드 — 주간 배치 실데이터 (data/signal_board.json)
    if not rows_all:
        st.info("시그널 보드 데이터가 없습니다 — 로컬에서 `python scripts/weekly_batch.py` 실행 후 커밋하면 표시됩니다.")
    else:
        by_stage: dict = {}
        for r in rows_all:
            by_stage.setdefault(r.get("단계", "관망"), []).append(r)
        summary = " · ".join(
            f"{s} {len(by_stage.get(s, []))}" for s in ("태동기", "확산기", "과열기", "쇠퇴기")
        )
        if by_stage.get("관망"):
            summary += f" · 관망 {len(by_stage['관망'])}"

        def lvl_word(v):
            return f'<span style="font-size:0.72rem;color:#475467;font-weight:600;">{"강세" if v >= 0 else "약세"}</span>'

        def mom_word(v):
            return f'<span style="font-size:0.72rem;color:#475467;font-weight:600;">{"강해지는 중" if v >= 0 else "약해지는 중"}</span>'

        def signed(v, suffix=""):
            cls = "sig-pos" if v > 0 else ("sig-neg" if v < 0 else "")
            return f'<span class="{cls}">{v:+.1f}{suffix}</span>'

        def krw_line(label, v):
            """주체별 13주 순매수 한 줄 — 매수 빨강 / 매도 파랑."""
            if v is None:
                return ""
            amt = f"{v / 1e4:+,.1f}조" if abs(v) >= 1e4 else f"{v:+,}억"
            color, word = ("#D63C48", "매수") if v > 0 else ("#2A6FDB", "매도")
            return (
                f'<span style="color:{FAINT};">{label}</span> '
                f'<span style="color:{color};font-weight:600;">{amt} {word}</span>'
            )

        def eok(v):
            """억 단위 축약 — 1조 이상은 조로."""
            return f"{v / 1e4:+,.1f}조" if abs(v) >= 1e4 else f"{v:+,.0f}억"

        def flow_cell(r):
            if r.get("외국인13주억") is None and r.get("큰손13주억") is None:
                return "—"
            lines = [
                krw_line("외국인", r.get("외국인13주억")),
                krw_line("연기금", r.get("연기금13주억")),
                krw_line("개인", r.get("개인13주억")),
            ]
            return "<br>".join(l for l in lines if l) or "—"

        def smart_buy(r):
            """외국인+연기금 13주 순매수 합 — 재매집 정렬 기준."""
            return (r.get("외국인13주억") or 0) + (r.get("연기금13주억") or 0)

        def flow_inline(r):
            """수급 3주체를 한 줄로 — 세로 3줄이라 행이 과하게 높아지던 문제."""
            if r.get("외국인13주억") is None and r.get("큰손13주억") is None:
                return f'<span style="color:{FAINT};">—</span>'
            # 행마다 금액 자릿수가 달라 '외·연·개'가 들쭉날쭉했다 — 금액 칸 폭을 고정하고
            # 오른쪽 정렬해 세 주체가 세로 열로 맞게 한다. 값이 없는 주체도 자리를 지킨다.
            parts = []
            for nm, v in (("외", r.get("외국인13주억")), ("연", r.get("연기금13주억")),
                          ("개", r.get("개인13주억"))):
                c = FAINT if v is None else (RED if v > 0 else (COOL if v < 0 else FAINT))
                parts.append(f'<span style="color:{FAINT};">{nm}</span>'
                             f'<span style="display:inline-block;width:4.6em;text-align:right;'
                             f'font-variant-numeric:tabular-nums;color:{c};font-weight:700;">'
                             f'{"—" if v is None else eok(v)}</span>')
            return ('<span style="white-space:nowrap;">'
                    + '<span style="display:inline-block;width:1.1em;"></span>'.join(parts) + '</span>')

        def stage_rows(rows, stage, decline_order=False):
            """단계 배지를 첫 행에만 두고 나머지는 비워, 그룹이 시각적으로 묶이게 한다."""
            if decline_order:
                rows = sorted(rows, key=lambda x: -smart_buy(x))
            else:
                rows = sorted(rows, key=lambda x: -(x.get("RS모멘텀") or -99))
            col, bg, action = STAGE_META.get(stage, (MUTED, "#F2F4F7", ""))
            out = ""
            for i, r in enumerate(rows):
                has = r.get("RS수준") is not None
                # 해외 행의 수급비고는 '해외' 배지 + 수급 열의 '—'와 중복이라 생략
                note = r.get("비고") or ("" if r.get("군") == "해외" else r.get("수급비고", "")) or ""
                first = i == 0
                badge = (f'<span style="display:inline-block;font-size:0.68rem;font-weight:800;'
                         f'color:{col};background:{bg};border-radius:5px;padding:3px 9px;">{stage}</span>'
                         f'<div style="font-size:0.64rem;color:{FAINT};margin-top:4px;line-height:1.4;">{action}</div>'
                         if first else "")
                out += (
                    f'<tr style="border-top:{"1px solid " + LINE if first and i == 0 else "1px solid #F2F5F9"};">'
                    f'<td style="width:96px;vertical-align:top;padding-top:11px;">{badge}</td>'
                    f'<td><b style="font-size:0.88rem;">{r["섹터"]}</b>'
                    + (f'<span style="font-size:0.6rem;font-weight:800;color:{NAVY};'
                       f'background:{BRAND_SOFT};border-radius:4px;padding:2px 6px;'
                       f'margin-left:6px;vertical-align:middle;">해외</span>'
                       if r.get("군") == "해외" else "")
                    # 섹터명 아래 상품명은 '그 ETF 가격으로 판정한 섹터'에만 붙인다.
                    # KRX섹터 17개는 지수로 판정하는데 상품명을 같이 적으면
                    # ETF 기준으로 판정한 것처럼 읽힌다(실제 오해 발생).
                    # '종가 기준'은 붙이지 않는다 — 헤더에 날짜와 함께 한 번,
                    # 상단 설명에 한 번 나오므로 행마다 9번 더 적을 이유가 없다.
                    + '<div style="font-size:0.68rem;color:%s;">' % FAINT
                    + " · ".join(x for x in (
                        r.get("KODEX") if r.get("군") != "KRX섹터" else "", note) if x)
                    + '</div></td>'
                    + (
                        f'<td class="num"><b style="font-size:0.98rem;">{signed(r["RS수준"])}</b>'
                        f'<div style="font-size:0.66rem;color:{FAINT};">{"강세" if r["RS수준"] >= 0 else "약세"}</div></td>'
                        f'<td class="num"><b style="font-size:0.98rem;">{signed(r["RS모멘텀"])}</b>'
                        f'<div style="font-size:0.66rem;color:{FAINT};">{"강해지는 중" if r["RS모멘텀"] >= 0 else "약해지는 중"}</div></td>'
                        if has else f'<td class="num" style="color:{FAINT};">—</td><td class="num" style="color:{FAINT};">—</td>'
                    )
                    + f'<td style="text-align:right;font-size:0.76rem;">{flow_inline(r)}</td></tr>'
                )
            return out

        # 헤더 1회 — 이전엔 단계마다 표를 따로 만들어 헤더가 3번 반복됐다
        TABLE_HEAD = (
            f'<table class="sig-table"><colgroup><col style="width:96px"><col>'
            f'<col style="width:104px"><col style="width:112px"><col style="width:31%"></colgroup>'
            f'<thead><tr>'
            f'<th>단계</th><th>섹터</th>'
            f'<th class="num">RS수준</th><th class="num">RS모멘텀</th>'
            f'<th style="text-align:right;">수급 참고 · 13주 순매수</th>'
            f'</tr></thead><tbody>'
        )
        groups_html = TABLE_HEAD
        for stage in ("태동기", "확산기", "과열기"):
            rows = by_stage.get(stage, [])
            if rows:
                groups_html += stage_rows(rows, stage)
        groups_html += "</tbody></table>"

        # KRX 섹터지수가 없어 KODEX ETF 종가로 판정하는 섹터 — 개수만 밝힌다.
        # 이름은 표에서 섹터명 아래에 이미 붙으므로 문장에 또 나열하지 않는다.
        _etf_priced = [r["섹터"] for r in rows_all if r.get("군") != "KRX섹터"]

        # 가격 날짜는 배치 실행일(asof)이 아니라 '완결된 마지막 주의 금요일'을 쓴다.
        # 배치를 언제 돌리든(금 21시 로컬 / 토 09시 Actions / 수동 재실행) 같은 값이
        # 나와야 하는데, asof는 돌린 날이라 하루씩 앞서 표시됐다.
        _price_asof = (sb.get("주간구간", "").split("~")[-1].strip()
                       or sb.get("asof", ""))

        # 단계별 개수를 칩으로 — "태동기 3 · 확산기 2" 텍스트보다 한눈에 들어온다
        _chips = ""
        for _s in ("태동기", "확산기", "과열기", "쇠퇴기", "관망"):
            _n = len(by_stage.get(_s, []))
            if not _n and _s == "관망":
                continue
            _c, _bg, _ = STAGE_META.get(_s, (MUTED, "#F2F4F7", ""))
            _chips += (f'<span style="display:inline-flex;align-items:center;gap:6px;'
                       f'font-size:0.72rem;font-weight:700;color:{_c};background:{_bg};'
                       f'border-radius:6px;padding:4px 10px;margin-right:6px;">{_s}'
                       f'<b style="font-size:0.82rem;">{_n}</b></span>')

        st.markdown(
            f'<div class="card">'
            f'<div style="display:flex;align-items:center;justify-content:space-between;'
            f'flex-wrap:wrap;gap:8px;margin-bottom:12px;">'
            f'<div>{_chips}</div>'
            f'<div style="font-size:0.68rem;color:{FAINT};font-weight:600;">'
            f'{_price_asof} 종가 기준 · 벤치마크 국내 {sb.get("benchmark", "KRX 300")}'
            f' · 해외 {sb.get("benchmark_해외", "—")}</div></div>'
            f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;'
            f'border-left:3px solid {BRAND};background:{BRAND_SOFT};'
            f'padding:8px 12px;border-radius:0 6px 6px 0;margin-bottom:14px;">'
            f'단계는 <b style="color:{NAVY};">가격(시장 대비 상대강도)만으로</b> 판정합니다 — '
            f'수급(13주 순매수)은 판정에 쓰지 않는 참고값으로, 구성종목의 투자자별 '
            f'순매수 합(한국투자증권 KIS API)입니다.<br>'
            f'가격은 <b style="color:{NAVY};">KRX 공식 섹터지수 종가</b>로 잽니다. '
            f'섹터지수가 없는 <b>{len(_etf_priced)}개</b>는 KODEX ETF 종가를 쓰며, '
            f'해당 섹터 아래 ETF명을 명시합니다.</div>'
            f"{groups_html}</div>",
            unsafe_allow_html=True,
        )

        decline = by_stage.get("쇠퇴기", []) + by_stage.get("관망", [])
        n_watch = sum(1 for r in decline if smart_buy(r) > 0)
        with st.expander(f"쇠퇴기·관망 ({len(decline)}) — 외국인·연기금이 매수 중인 재매집 후보 {n_watch}개를 상단 배치"):
            st.markdown(
                TABLE_HEAD + stage_rows(decline, "쇠퇴기", decline_order=True) + "</tbody></table>",
                unsafe_allow_html=True,
            )

        with st.expander("지표 설명 · 수치 근거"):
            st.markdown(
                f"""
##### 단계 판정 — 상대강도 국면

- **상대강도(RS)** = 섹터 가격 ÷ KRX 300 — 시장을 이기면 오르는 값
- **RS수준** = 상대강도가 자기 26주(반년) 평균보다 몇 % 위/아래인가 → **강세/약세의 현재 위치**
- **RS모멘텀** = 상대강도의 4주 평균이 13주(한 분기) 평균 대비 몇 %인가 → **강해지는 중/약해지는 중의 방향**

상대강도의 **수준**과 **방향**으로 4국면을 나눕니다. RRG(Relative Rotation Graph)의 아이디어에서 착안했고, 계산식과 기간은 직접 정했습니다 — RRG 원 공식은 공개되지 않아 Bloomberg 등의 값과는 다릅니다.

| RS수준 | RS모멘텀 | 단계 | 뜻 |
|--------|---------|------|-----|
| − 약세 | + 강해짐 | 🟡 태동기 | 소외됐다가 돌아서는 중 |
| + 강세 | + 강해짐 | 🔴 확산기 | 주도하며 더 강해짐 |
| + 강세 | − 약해짐 | 🔵 과열기 | 아직 강자지만 꺾이기 시작 |
| − 약세 | − 약해짐 | ⚪ 쇠퇴기 | 소외가 깊어짐 |

관망 = 이력 26주 미만이거나 수집 실패로 판정 유보.

##### 수급 열 — 참고 정보이며, 판정·채점에 쓰지 않습니다

구성종목의 **최근 13주(약 1분기) 순매수 합**을 외국인·연기금·개인으로 나눠 원액 그대로 보여줍니다.

- **판정에 쓰지 않는 이유 (실측)**: 매매는 제로섬이라 기관·외국인과 개인의 순매수는 거의 정확히 반대 부호입니다 — 즉 수급이 주는 실질 정보는 "기관·외국인이 사느냐 파느냐" 하나뿐이라, 4단계 판정을 지지·반박하는 용도로는 정보량이 부족합니다. 가격 판정과의 "일치 배지"를 붙여봤으나 일치율이 3/22에 그쳤고, 시장 상대화로 보정해도 2/22로 오히려 악화되어 폐기했습니다.
- **수급의 고유 가치**: 가격이 아직 움직이지 않은 "조용한 매집"은 가격 지표에 존재하지 않는 정보입니다. 그래서 쇠퇴기 표에서만 **외국인·연기금 매수 강도가 높은 섹터(재매집 후보)를 상단에 배치**하는 데 사용합니다 (정렬 = 외국인+연기금 13주 순매수 합 내림차순).
- **13주(분기) 창을 쓰는 근거 (실측)**: 2주·4주 창은 부호가 연 10~18회 뒤집혀 판독 불가, 13주는 연 ~4회로 안정적이며, 반도체의 구조적 매도 전환도 단기 창보다 먼저·한 번에 포착했습니다.

##### 데이터 출처·수집

| 항목 | 출처 | 비고 |
|------|------|------|
| 가격 (1군 17개 섹터) | KRX 공식 섹터지수 | 코스피+코스닥 통합 |
| 가격 (2군 5개 테마) | KODEX 테마 ETF 종가 | 방산·2차전지·조선·AI전력·원자력 |
| 가격 (3군 4개 해외) | KODEX 해외 ETF 종가 | 미국반도체·미국AI전력·미국AI테크·미국우주항공 |
| 수급 구성종목 명부 | 1군 = KRX 섹터지수 구성종목 / 2·3군 = ETF PDF | 공식 공시 명부 — 자의적 선별 없음 |
| 투자자별 순매수 | 한국투자증권 KIS Open API (종목별 투자자 매매동향) | 주 1회 배치 수집 |
| 벤치마크 | 국내 KRX 300 / 해외 KODEX 미국S&P500 | 코스닥 쏠림 왜곡 방지 · 해외는 달러 기준 시장과 비교 |

##### 알아둘 점

- 기간(26/13/4주)은 반년·한 분기·약 한 달로 맞춘 값이며, 과거 데이터로 검증한 최적값은 아닙니다.
- 경계값 부근(RS모멘텀 ±0.5 이내 등)에서는 라벨이 주 단위로 바뀔 수 있습니다 — 라벨보다 원값을 먼저 확인하세요.
- 과열기의 대응(수확 지속 vs 소구 전환의 비중)은 데이터가 아니라 경영 판단의 영역입니다. 보드는 국면 정보와 근거까지만 제공합니다.
"""
            )
    st.write("")

    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    sub_header("03", "관심과 화제", "대중 검색량(수요) · 언론 언급량(화제성) — 콘텐츠 소재의 근거")

    # ── 실시간 뉴스 키워드 언급량 + 시장 트렌드 브리핑 (구글 뉴스 RSS · 실데이터)
    kw_counts, articles, news_live = load_news_mentions(NEWS_END)
    search_deltas, search_live = load_theme_search(LAB_ASOF)

    nc1, nc2 = st.columns([6, 6], gap="large")
    with nc1:
        # 테마 검색량 — 대중 관심(수요)의 측정. 네이버 데이터랩 주간 검색량.
        def naver_news_link(query: str) -> str:
            return "https://search.naver.com/search.naver?where=news&query=" + quote(query)

        names = [g for g, _ in D.THEME_SEARCH_GROUPS if g in search_deltas]
        names.sort(key=lambda n: -search_deltas[n])
        rows_html = ""
        for n in names:
            v = search_deltas[n]
            s_cls = "kw-rise" if v >= 0 else "kw-fall"
            rows_html += (
                f'<a class="kw-link" href="{naver_news_link(n)}" target="_blank">'
                f'<div class="kw-row"><span class="kw-name">{n} ↗</span>'
                f'<span class="kw-badge {s_cls}">검색 {v:+.1f}%</span></div></a>'
            )
        live_tag = "데이터랩 실데이터" if search_live else "데모 — NAVER API 키 설정 시 실데이터"
        st.markdown(
            f'<div class="card"><div class="card-title">테마 검색량 (주간) '
            f'<span style="font-size:0.7rem;color:{FAINT};font-weight:600;">네이버 데이터랩 · 전주 대비 증감 · {live_tag}</span></div>'
            f"{rows_html}"
            f'<div style="font-size:0.7rem;color:{GRAY};margin-top:8px;">'
            f'대중이 실제로 검색한 양의 변화 — 관심(수요)의 측정치입니다. 클릭 시 관련 기사로 이동</div></div>',
            unsafe_allow_html=True,
        )
    with nc2:
        # 금주 언론 이슈 — 헤드라인에서 많이 다뤄진 주제 순 (화제성 기준)
        pat_map = dict(getattr(D, "NEWS_KW_PATTERNS", []))
        issue_blocks = ""
        shown = set()  # 여러 키워드에 걸치는 기사는 첫 블록에만 노출
        for k in kw_counts[:4]:
            pat = pat_map.get(k["키워드"])
            matched = [a for a in articles if pat and re.search(pat, a["title"])]
            hits = [a for a in matched if a["title"] not in shown][:2]
            if not hits:  # 전부 앞 블록에 노출된 경우 대표 기사 1건은 유지
                hits = matched[:1]
            shown.update(a["title"] for a in hits)
            links = "".join(
                f'<a href="{a["link"]}" target="_blank" style="display:block;font-size:0.79rem;'
                f'color:#374151;text-decoration:none;padding:2px 0;white-space:nowrap;'
                f'overflow:hidden;text-overflow:ellipsis;">– {a["title"]}</a>'
                for a in hits
            )
            issue_blocks += (
                f'<div style="padding:9px 0;border-bottom:1px solid #F0F2F7;">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:3px;">'
                f'<span style="font-size:0.86rem;font-weight:800;color:{INK};">{k["키워드"]}</span>'
                f'<span class="kw-badge" style="background:#F2F4F7;color:#475467;">기사 {k["언급량"]}건</span></div>'
                f"{links}</div>"
            )
        if not issue_blocks:
            issue_blocks = f'<div style="font-size:0.8rem;color:{GRAY};">뉴스 데이터를 불러오지 못했습니다.</div>'
        news_tag = "구글 뉴스 실시간" if news_live else "수집 실패"
        st.markdown(
            f'<div class="card"><div class="card-title">금주 언론 이슈 '
            f'<span style="font-size:0.7rem;color:{FAINT};font-weight:600;">ETF 헤드라인 {len(articles)}건 · 언급 많은 순 · {news_tag}</span></div>'
            f"{issue_blocks}"
            f'<div style="font-size:0.7rem;color:{GRAY};margin-top:8px;">'
            f'이번 주 언론이 가장 많이 다룬 주제 순 — 화제성의 측정치입니다. 콘텐츠 소재로 활용</div></div>',
            unsafe_allow_html=True,
        )
        if articles:
            with st.expander(f"콘텐츠 소재함 — 전체 기사 보기 ({len(articles)}건)"):
                st.markdown("\n".join(f"- [{a['title']}]({a['link']})" for a in articles))
    st.write("")

    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    sub_header("04", "금주 성과와 수급", "섹터별 실제 주간 수익률과 외국인·연기금 자금 흐름")

    # 섹터별 실제 주간 수익률 · 주간 수급 — 주간 배치 실데이터 (data/signal_board.json)
    _sb_wk = SIGNAL
    wk_rows = [r for r in _sb_wk.get("board", []) if r.get("주간수익률") is not None]
    wk_range = _sb_wk.get("주간구간", "")
    wk_bench = _sb_wk.get("벤치주간수익률")

    t1, t2 = st.columns([6, 6], gap="large")
    with t1:
        if wk_rows:
            srt = sorted(wk_rows, key=lambda r: r["주간수익률"])
            vals = [r["주간수익률"] for r in srt]
            fig_th = go.Figure(
                go.Bar(x=vals, y=[r["섹터"] for r in srt], orientation="h",
                       marker_color=[RED if v >= 0 else COOL for v in vals],
                       text=[f"{v:+.1f}%" for v in vals], textposition="outside",
                       cliponaxis=False,
                       hovertemplate="%{y}<br>주간 수익률 %{x:.2f}%<extra></extra>")
            )
            # 높이를 섹터 수에 비례시킨다 — 560px 고정이라 섹터가 22→26개로 늘자
            # 막대가 눌리면서 제목·상단 막대가 잘렸다 (③ 탭 차트와 같은 방식)
            _h_th = max(420, len(srt) * BAR_ROW_PX + CHART_CHROME_PX)
            fig_th = base_layout(fig_th, height=_h_th)
            fig_th.update_layout(
                title=dict(
                    text=f"섹터별 주간 수익률  <span style='font-size:12px;color:#98A2B3'>한국거래소 통계정보 · {wk_range}</span>",
                    font=dict(size=15)),
                margin=dict(l=8, r=8, t=56, b=8))
            fig_th.update_xaxes(ticksuffix="%", range=[min(vals) * 1.35 - 0.3, max(vals) * 1.3 + 0.3])
            st.plotly_chart(fig_th, use_container_width=True)
            if wk_bench is not None:
                st.caption(f"해석 기준선 — 같은 주간 KRX 300 {wk_bench:+.1f}% (시그널 보드와 동일 벤치마크)")
        else:
            st.info("주간 수익률 데이터가 없습니다 — `python scripts/weekly_batch.py` 재실행 후 커밋하면 표시됩니다.")
    with t2:
        f_rows = [r for r in wk_rows if r.get("외국인1주억") is not None]
        if f_rows:
            xs = [r["주간수익률"] for r in f_rows]
            ys = [(r.get("외국인1주억") or 0) + (r.get("연기금1주억") or 0) for r in f_rows]
            fig_sc = go.Figure(
                go.Scatter(
                    x=xs, y=ys, mode="markers+text", text=[r["섹터"] for r in f_rows],
                    textposition="top center", textfont=dict(size=11, color="#4B5468"),
                    marker=dict(size=13, color=[RED if v > 0 else COOL for v in ys],
                                opacity=0.8, line=dict(width=1, color="white")),
                    hovertemplate="<b>%{text}</b><br>주간 수익률 %{x:.2f}%<br>외국인+연기금 주간 순매수 %{y:,.0f}억<extra></extra>",
                )
            )
            # 좌측 막대차트와 높이를 맞춰 두 열이 나란히 끝나게 한다
            _h_sc = max(420, len(wk_rows) * BAR_ROW_PX + CHART_CHROME_PX)
            fig_sc = base_layout(fig_sc, height=_h_sc)
            fig_sc.update_layout(
                title=dict(text="주간 수익률 × 수급 맵  <span style='font-size:12px;color:#98A2B3'>붉은색 = 외국인·연기금 순매수, 파란색 = 순매도</span>", font=dict(size=15)),
                xaxis_title="주간 수익률(%)", yaxis_title="외국인+연기금 주간 순매수(억원)",
                margin=dict(l=8, r=8, t=56, b=8),
            )
            fig_sc.update_xaxes(showgrid=True, gridcolor="#F0F2F7", zeroline=True, zerolinecolor="#D9DEE9")
            fig_sc.update_yaxes(zeroline=True, zerolinecolor="#D9DEE9")
            st.plotly_chart(fig_sc, use_container_width=True)
        elif wk_rows:
            st.info("주간 수급 데이터가 없습니다 — 배치 재실행 후 표시됩니다.")

    # ══════════ 섹터 유니버스 — 국면 판정의 근거가 된 종목 묶음 ══════════
    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    # 명부 수집일은 부제에 붙인다. 이 명부는 보기용이 아니라 수급 열(13주 순매수)을
    # 합산하는 기준이라 '언제 것인지'가 숫자의 전제가 된다. 섹션 맨 아래 캡션에
    # 두면 위 표와 멀어 연결이 안 보인다(실제로 혼동 발생).
    _uni_data = load_sector_universe()
    _uni_asof = _uni_data.get("asof", "")
    sub_header("05", "섹터 유니버스",
               "위 판정이 어떤 종목 묶음을 근거로 했는지 확인"
               + (f" · {_uni_asof} 기준" if _uni_asof else ""))
    st.markdown(
        f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;margin-bottom:12px;">'
        f'섹터마다 종목 명부의 출처가 다릅니다. <b>KRX 섹터지수가 있는 17개</b>는 그 지수의 '
        f'구성종목을, <b>KRX 지수가 없는 9개</b>(방산 · 2차전지 · 조선 · AI·전력 · 원자력 · '
        f'미국반도체 · 미국AI전력 · 미국AI테크 · 미국우주항공)는 해당 '
        f'<b>KODEX ETF의 구성내역(PDF)</b>을 씁니다 — 어느 쪽이든 <b>공시 명부를 그대로</b> 쓰며 '
        f'종목을 임의로 고르지 않습니다.</div>',
        unsafe_allow_html=True)
    _uni_secs = _uni_data.get("sectors", [])
    if _uni_secs:
        _by_name = {s["섹터"]: s for s in _uni_secs}
        _order = [r["섹터"] for r in rows_all if r["섹터"] in _by_name] or list(_by_name)
        u1, u2 = st.columns([4, 8], gap="large")
        with u1:
            pick_sec = st.selectbox("섹터 선택", _order, key="uni_pick")
            s = _by_name[pick_sec]
            stg = next((r.get("단계", "") for r in rows_all if r["섹터"] == pick_sec), "")
            _sc, _sbg, _ = STAGE_META.get(stg, (NAVY, BRAND_SOFT, ""))
            st.markdown(
                f'<div class="card" style="padding:12px 15px;border-left:3px solid {_sc};">'
                f'<div style="font-size:0.68rem;color:{FAINT};font-weight:700;letter-spacing:.06em;">현재 국면</div>'
                f'<div style="font-size:1.1rem;font-weight:800;color:{_sc};margin-top:2px;">{stg or "—"}</div>'
                f'<div style="font-size:0.74rem;color:{MUTED};margin-top:9px;line-height:1.6;">'
                f'{s.get("기준","")}<br><b style="color:{INK};">{s.get("종목수",0)}종목</b> · {s.get("군","")}</div></div>',
                unsafe_allow_html=True)
        with u2:
            items = s.get("종목", [])
            if items:
                # 이 표는 '섹터에 어떤 종목이 들어가는가'를 보는 곳이다. 비중은 목적도
                # 아니고 수급 합산에도 쓰지 않으므로 표시하지 않는다 —
                # 모든 군을 같은 칩 형식으로 통일한다.
                cells = "".join(
                    f'<span style="display:inline-block;font-size:0.78rem;color:{INK};'
                    f'background:#F5F6FA;border:1px solid #EAEDF3;border-radius:6px;'
                    f'padding:4px 10px;margin:0 6px 6px 0;">{it["종목명"]}'
                    + (f'<span style="color:{FAINT};font-size:0.68rem;margin-left:5px;">'
                       f'{it["티커"]}</span>' if it.get("티커") else "")
                    + '</span>'
                    for it in items[:40])
                rows_u = f'<div style="padding:4px 0;">{cells}</div>'
                cap = ("KODEX ETF 구성내역(PDF) · KRX가 해외 보유분의 티커를 제공하지 않아 종목명만"
                       if s.get("군") == "해외" else
                       "KODEX ETF 구성내역(PDF)" if s.get("군") == "테마" else
                       "KRX 섹터지수 구성종목")
                st.markdown(f'<div class="card" style="padding:10px 16px;">{rows_u}</div>',
                            unsafe_allow_html=True)
                st.caption(cap)
            else:
                st.info(s.get("비고", "구성종목을 수집하지 못했습니다."))
    else:
        st.info("섹터 유니버스 데이터가 없습니다 — 로컬에서 `python scripts/sector_universe.py` 실행 후 커밋하면 표시됩니다.")


# ──────────────────────────────────────────────
# ② 채널 모니터링 — 캠페인 보드(배너 배치) + 유튜브·블로그·뉴스
# ──────────────────────────────────────────────
with tab_channel:
    st.write("")
    section_header("STEP 2 · MONITOR", "채널 모니터링", "경쟁 운용사가 지금 무엇을 밀고 있는지 — 공식 홈페이지 배너·유튜브·블로그·뉴스를 수집합니다.")
    st.write("")

    blogs = upto(load_blogs())
    _week_ago = (TODAY - dt.timedelta(days=7)).isoformat()

    # ── 경쟁사 캠페인 보드 — 주간 배치(data/channel_board.json) + RSS 실시간
    ch_data = CHANNEL
    ch_brands = {b["브랜드"]: b for b in ch_data.get("brands", [])}

    def brand_themes(brand: str) -> str:
        """배너·영상·블로그 제목에서 테마 키워드 매칭 (뉴스 소재함과 동일한 사전)."""
        texts = [x["제목"] for x in ch_brands.get(brand, {}).get("배너", [])]
        texts += [v["title"] for v in youtube.get(brand, [])[:5]]
        texts += [p["title"] for p in blogs.get(brand, [])[:5]]
        found = []
        for kw, pat in getattr(D, "NEWS_KW_PATTERNS", []):
            if any(re.search(pat, t) for t in texts):
                found.append(kw)
            if len(found) >= 3:
                break
        return " · ".join(found) if found else "—"

    NEW_BADGE = ('<span style="font-size:0.6rem;font-weight:800;color:#fff;background:#D63C48;'
                 'border-radius:4px;padding:1px 5px;margin-left:6px;vertical-align:middle;">NEW</span>')

    def feed_row(chip: str, title: str, right: str, link: str, badge: str = "") -> str:
        """소스 피드 한 줄 — 좌측 출처 칩 + 제목 + 우측 정보 (2번째 이미지 스타일)."""
        return (
            f'<a class="kw-link" href="{link}" target="_blank"><div class="kw-row" style="align-items:center;">'
            f'<span style="font-size:0.7rem;font-weight:700;color:#475467;background:#F2F4F7;'
            f'border-radius:5px;padding:2px 8px;margin-right:10px;white-space:nowrap;'
            f'display:inline-block;min-width:80px;text-align:center;">{chip}</span>'
            f'<span class="kw-name" style="flex:1;font-size:0.84rem;font-weight:600;">{title}</span>{badge}'
            f'<span style="font-size:0.72rem;color:{GRAY};white-space:nowrap;margin-left:10px;">{right}</span>'
            f'</div></a>'
        )

    grp_amc, grp_sec, grp_bank = st.tabs(["운용사", "증권 (판매채널)", "은행 (판매채널)"])

    partners = upto(load_partners())

    def partner_group(group: str, note: str):
        """증권/은행 서브탭 — 운용사 탭과 같은 형식(번호 소제목·같은 카드)으로 ETF 마케팅만 본다.

        판매채널에는 연말정산·IRP 세액공제 같은 연금 안내가 많지만, IRP·ISA는 ETF를 담는
        그릇일 뿐이라 ETF 수요를 뜻하지 않는다. ETF를 직접 다룬 게시물·기사만 남긴다.
        섹션은 운용사 탭과 1:1 — 은행은 이벤트 페이지를 읽을 수 없어 02를 뉴스가 맡는다."""
        rows = [c for c in D.PARTNER_CHANNELS if c["그룹"] == group]
        feed = [f for f in partners if f["그룹"] == group]
        etf = [f for f in feed if re.search(D.ETF_CONTENT_PAT, f["title"])]
        news_all = upto(load_partner_news(NEWS_END))
        news = {c["회사"]: news_all.get(c["회사"], []) for c in rows}
        n_news = sum(len(v) for v in news.values())
        n = len(rows)

        def _ago(s) -> str:
            try:
                d = (TODAY - dt.date.fromisoformat(str(s)[:10])).days
            except (ValueError, TypeError):
                return "—"
            return "오늘" if d <= 0 else "어제" if d == 1 else f"{d}일"

        def _empty_card(msg: str) -> str:
            return (f'<div class="card" style="padding:12px 14px;display:flex;align-items:center;'
                    f'justify-content:center;min-height:120px;font-size:0.76rem;color:{FAINT};'
                    f'text-align:center;"><div>{msg}</div></div>')   # flex 안 <br>은 줄을 안 바꾼다

        # ── 01 ETF 노출 — 회사별로 ETF를 직접 다룬 것이 몇 건인가
        sub_header("01", "ETF 노출", f"{n}개사 유튜브·블로그·뉴스 중 ETF를 직접 다룬 것")
        cols = st.columns(n, gap="small")
        for col, ch in zip(cols, rows):
            mine = [f for f in etf if f["회사"] == ch["회사"]]
            n_yt = sum(1 for f in mine if f["소스"] == "유튜브")
            n_bl = sum(1 for f in mine if f["소스"] == "블로그")
            n_nw = len(news[ch["회사"]])
            tot = n_yt + n_bl + n_nw
            col.markdown(
                f'<div class="card" style="padding:11px 10px;text-align:center;'
                f'{"border-color:" + BRAND + ";box-shadow:0 0 0 1px " + BRAND + " inset;" if tot else ""}">'
                f'<div style="font-weight:800;font-size:0.85rem;">{ch["회사"]}</div>'
                f'<div style="font-size:1.55rem;font-weight:800;line-height:1.1;margin:5px 0 3px;'
                f'color:{BRAND if tot else FAINT};">{tot}<span style="font-size:0.68rem;'
                f'margin-left:3px;">건</span></div>'
                f'<div style="font-size:0.7rem;color:{GRAY};">유튜브 {n_yt} · '
                f'{"블로그 " + str(n_bl) if ch["blog"] else "블로그 미운영"} · 뉴스 {n_nw}</div></div>',
                unsafe_allow_html=True)
        st.caption(f"유튜브·블로그 최근 게시물 {len(feed)}건 중 ETF를 직접 다룬 것 {len(etf)}건 · "
                   f"최근 30일 ETF 기사 {n_news}건 — 제목에 ETF·상장지수·커버드콜이 들어간 것만 셉니다.")

        # ── 02 ETF 이벤트·서비스 — 뉴스 (운용사 탭 '진행 중 이벤트' 자리)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("02", "ETF 이벤트·서비스 — 뉴스",
                   f"제목에 회사명과 ETF가 함께 있는 기사 · 구글 뉴스 최근 30일 {n_news}건")
        _nfail = getattr(D, "PARTNER_NEWS_STATUS", {})
        cols = st.columns(n, gap="small")
        for col, ch in zip(cols, rows):
            arts = news[ch["회사"]]
            body = "".join(
                f'<a href="{a["url"]}" target="_blank" style="display:block;text-decoration:none;'
                f'padding:7px 0;border-top:{"1px solid " + LINE if i else "none"};">'
                f'<div style="font-size:0.78rem;font-weight:600;color:{INK};line-height:1.45;">'
                f'{a["title"][:60]}</div><div style="font-size:0.66rem;color:{FAINT};margin-top:3px;">'
                f'{a["source"]}{" · " + a["date"] if a["date"] else ""}</div></a>'
                for i, a in enumerate(arts)) or (
                f'<div style="font-size:0.75rem;color:{FAINT};padding:10px 0;">'
                f'{"수집 실패" if ch["회사"] in _nfail else "최근 30일 ETF 기사 없음"}</div>')
            col.markdown(
                f'<div class="card" style="padding:12px 14px;height:100%;border-top:3px solid {NAVY};">'
                f'<div style="font-size:0.78rem;font-weight:800;color:{NAVY};margin-bottom:6px;">'
                f'{ch["회사"]}</div>{body}</div>', unsafe_allow_html=True)
        st.write("")

        # ── 03 공식 유튜브 — ETF 영상
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("03", "공식 유튜브 — ETF 영상", f"{n}개사 채널 RSS 실시간 · 회사별 최신 ETF 영상 1건")
        cols = st.columns(n, gap="small")
        for col, ch in zip(cols, rows):
            v = next((f for f in etf if f["회사"] == ch["회사"] and f["소스"] == "유튜브"), None)
            if not v:
                n_seen = sum(1 for f in feed if f["회사"] == ch["회사"] and f["소스"] == "유튜브")
                col.markdown(_empty_card(f'<b style="color:{INK};">{ch["회사"]}</b><br>'
                                         f'최근 영상 {n_seen}개 중<br>ETF 영상 없음'),
                             unsafe_allow_html=True)
                continue
            views = f"{v['views']:,}회 · " if v.get("views") else ""
            col.markdown(
                f'<div class="yt-card"><a class="yt-real-thumb" href="{v["link"]}" target="_blank">'
                f'<img src="{v["thumb"]}" alt="thumbnail" loading="lazy" referrerpolicy="no-referrer">'
                f'<span class="yt-brand-chip">{ch["회사"]}</span></a>'
                f'<div class="yt-body"><a class="yt-title" href="{v["link"]}" target="_blank">{v["title"]}</a>'
                f'<div class="yt-meta">{views}{v["date"]}</div></div></div>', unsafe_allow_html=True)
        st.write("")

        # ── 04 공식 블로그 — ETF 글 (운용사 탭 04와 같은 2열 목록)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("04", "공식 블로그 — ETF 글", "회사별 최신 ETF 글 4건 · 네이버 블로그 RSS 실시간")
        bcols = st.columns(2, gap="large")
        for i, ch in enumerate(rows):
            if not ch["blog"]:
                items = (f'<div style="font-size:0.75rem;color:{GRAY};padding:4px 0;">'
                         f'네이버 블로그 미운영 — 유튜브만 수집합니다</div>')
                head = "블로그 미운영"
            else:
                seen_n = sum(1 for f in feed if f["회사"] == ch["회사"] and f["소스"] == "블로그")
                posts = [f for f in etf if f["회사"] == ch["회사"] and f["소스"] == "블로그"][:4]
                items = "".join(
                    f'<a class="kw-link" href="{p_["link"]}" target="_blank">'
                    f'<div class="kw-row" style="align-items:center;">'
                    f'<span class="kw-name" style="flex:1;min-width:0;overflow:hidden;'
                    f'text-overflow:ellipsis;white-space:nowrap;font-size:0.82rem;">{p_["title"]}</span>'
                    f'<span style="flex:none;font-size:0.72rem;color:{GRAY};white-space:nowrap;'
                    f'margin-left:10px;">{_ago(p_["date"])}</span></div></a>' for p_ in posts) or (
                    f'<div style="font-size:0.75rem;color:{GRAY};padding:4px 0;">'
                    f'최근 글 {seen_n}건 중 ETF 글 없음</div>')
                head = f"ETF 글 {len(posts)}건"
            bcols[i % 2].markdown(
                f'<div class="card" style="padding:10px 16px;margin-bottom:14px;">'
                f'<div class="card-title" style="margin-bottom:2px;">{ch["회사"]}'
                f'<span style="font-size:0.7rem;font-weight:600;color:{FAINT};margin-left:9px;">'
                f'{head}</span></div>{items}</div>', unsafe_allow_html=True)
        st.caption(note)

    with grp_sec:
        st.write("")
        partner_group("증권", "유튜브·네이버 블로그 RSS(30분 캐시) + 구글 뉴스(1시간 캐시) · "
                              "토스증권·한국투자증권은 네이버 블로그 미운영으로 유튜브만 수집")
    with grp_bank:
        st.write("")
        partner_group("은행", "유튜브·네이버 블로그 RSS(30분 캐시) + 구글 뉴스(1시간 캐시) · "
                              "신한은행은 네이버 블로그 미운영으로 유튜브만 수집 · 은행의 ETF는 주로 퇴직연금(IRP) "
                              "계좌 안에서 팔리지만, 연금·IRP 안내 글은 ETF 마케팅이 아니라 세지 않습니다")

    with grp_amc:
        st.write("")
        # ── ① 공식 홈페이지 — 메인 배너 (브랜드별 1행, 우측=콘텐츠 테마)
        sub_header("01", "공식 홈페이지 — 메인 배너", "브랜드별 메인 영역 노출 · 주 1회 배치 수집")
        st.markdown(
            f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;'
            f'border-left:3px solid {BRAND};background:{BRAND_SOFT};'
            f'padding:8px 12px;border-radius:0 6px 6px 0;margin-bottom:12px;">'
            f'각 운용사 홈 <b>메인 영역의 첫 번째 노출</b>입니다. 우측은 그것이 '
            f'<b>무엇을 주목하는지</b> — 상품명이 있으면 상품명, 없으면 테마나 카테고리입니다. '
            f'링크는 모두 <b>해당 운용사 공식 홈페이지</b>로 연결됩니다. '
            f'<span style="color:{RED};font-weight:700;">NEW</span> = 전주에 없던 배너.</div>',
            unsafe_allow_html=True,
        )
        if ch_brands:
            hp_rows = ""
            for brand in D.ISSUERS:
                info = ch_brands.get(brand, {})
                banners = info.get("배너", [])
                if banners:
                    b = banners[0]
                    _focus = D.banner_focus(b["제목"])
                    _right = (f'<span style="font-size:0.78rem;font-weight:700;color:{NAVY};'
                              f'white-space:nowrap;">{_focus}</span>' if _focus else
                              f'<span style="font-size:0.74rem;color:{FAINT};">—</span>')
                    hp_rows += feed_row(brand, b["제목"][:52], _right,
                                        info.get("홈", "#"), NEW_BADGE if b.get("NEW") else "")
                else:
                    hp_rows += feed_row(
                        brand, f'<span style="color:{GRAY};">{info.get("비고", "수집된 배너 없음")}</span>',
                        "", info.get("홈", "#"))
            st.markdown(f'<div class="card" style="padding:8px 16px;">{hp_rows}</div>', unsafe_allow_html=True)

            with st.expander("브랜드별 전체 배너 보기"):
                bcols = st.columns(2, gap="large")
                for i, brand in enumerate(D.ISSUERS):
                    banners = ch_brands.get(brand, {}).get("배너", [])
                    items = "".join(
                        f'<a href="{b["링크"]}" target="_blank" style="display:block;font-size:0.8rem;color:#374151;'
                        f'text-decoration:none;padding:3px 0;border-bottom:1px solid #F5F6FA;">'
                        + ('<span style="color:#D63C48;font-weight:800;">NEW </span>' if b.get("NEW") else "")
                        + f'{b["제목"][:52]}</a>'
                        for b in banners
                    ) or f'<div style="font-size:0.75rem;color:{GRAY};">수집된 배너 없음</div>'
                    bcols[i % 2].markdown(
                        f'<div style="margin-bottom:14px;"><div style="font-weight:800;font-size:0.88rem;margin-bottom:2px;">{brand}</div>{items}</div>',
                        unsafe_allow_html=True,
                    )
        else:
            st.info("배너 데이터가 없습니다 — 로컬에서 `python scripts/channel_batch.py` 실행 후 커밋하면 표시됩니다.")

        # ── ② 진행 중 이벤트 — 기간이 명시된 실제 캠페인
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        _ev_brands = [(b, ch_brands[b]["이벤트목록"]) for b in D.ISSUERS
                      if ch_brands.get(b, {}).get("이벤트목록")]
        _n_live = sum(1 for _, evs in _ev_brands for e in evs if e.get("상태") == "진행중")
        sub_header("02", "진행 중 이벤트",
                   f"기간이 명시된 실제 캠페인 · 진행 중 {_n_live}건")
        st.markdown(
            f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;'
            f'border-left:3px solid {BRAND};background:{BRAND_SOFT};'
            f'padding:8px 12px;border-radius:0 6px 6px 0;margin-bottom:12px;">'
            f'각 브랜드 공식 홈페이지 이벤트 페이지에 올라온, 지금 진행 중인 이벤트와 기간입니다. '
            f'어느 브랜드가 <b>어떤 상품을 어떤 방식</b>(퀴즈·보유 인증·신규 상장 기념 등)으로 '
            f'<b>언제까지</b> 판촉하는지 볼 수 있습니다. '
            f'{len(D.ISSUERS)}개 브랜드를 매주 확인하며, 진행 중인 건이 있는 브랜드만 싣습니다.'
            # KODEX 이벤트가 걸려 있을 때만 ③과의 연결을 밝힌다 — 없는 주엔 의미 없는 문장이다
            + (' KODEX 이벤트는 ③ 효과 측정의 집행 기간으로 쓰입니다.'
               if any(e.get("상태") == "진행중"
                      for e in ch_brands.get("KODEX", {}).get("이벤트목록", [])) else "")
            + '</div>',
            unsafe_allow_html=True)
        # 진행 중이 없는 브랜드는 카드를 만들지 않는다 — '진행 중 0건'만 적힌 빈 카드가
        # 늘어나면 정작 걸려 있는 캠페인이 묻힌다. 대신 아래 한 줄로 확인 사실만 남긴다.
        _ev_live = [(b, [e for e in evs if e.get("상태") == "진행중"], evs)
                    for b, evs in _ev_brands]
        _ev_none = [b for b, live, _ in _ev_live if not live]
        _ev_live = [(b, live, evs) for b, live, evs in _ev_live if live]
        if _ev_live:
            _today_iso = TODAY.isoformat()
            for _b, _live, _evs in _ev_live:
                _rows = ""
                for e in sorted(_live, key=lambda x: x.get("종료") or "9999")[:8]:
                    _end = e.get("종료") or ""
                    _left = ""
                    if _end >= _today_iso:
                        _d = (dt.date.fromisoformat(_end) - TODAY).days
                        _left = (f'<span style="color:{RED};font-weight:700;">D-{_d}</span>'
                                 if _d <= 14 else f'<span style="color:{MUTED};">D-{_d}</span>')
                    _rows += (
                        f'<a class="kw-link" href="{e["링크"]}" target="_blank">'
                        f'<div class="kw-row" style="align-items:center;">'
                        f'<span class="kw-name" style="flex:1;font-size:0.83rem;font-weight:600;">'
                        f'{e["제목"]}</span>'
                        f'<span style="font-size:0.72rem;color:{FAINT};white-space:nowrap;'
                        f'margin:0 10px;">{e.get("시작","")} ~ {_end}</span>'
                        f'<span style="font-size:0.72rem;white-space:nowrap;min-width:44px;'
                        f'text-align:right;">{_left}</span></div></a>')
                st.markdown(
                    f'<div class="card" style="padding:8px 16px;margin-bottom:12px;">'
                    f'<div style="font-size:0.8rem;font-weight:800;color:{INK};padding:4px 0;">'
                    f'{_b} <span style="font-size:0.7rem;color:{FAINT};font-weight:600;">'
                    f'진행 중 {len(_live)}건</span></div>'
                    f'{_rows}</div>', unsafe_allow_html=True)
        elif _ev_brands:
            st.info(f"진행 중인 이벤트가 없습니다 — {len(D.ISSUERS)}개 브랜드 모두 확인했습니다.")
        else:
            st.info("이벤트 데이터가 없습니다 — `python scripts/channel_batch.py` 실행 후 커밋하면 표시됩니다.")
        if _ev_none:
            # '수집은 했는데 진행 중이 없다'와 '아예 못 봤다'를 구분해 준다
            st.caption(f"진행 중 없음 — {' · '.join(_ev_none)}")

        # 개별 이벤트까지는 못 긁지만 이벤트 메뉴는 운영하는 브랜드 — 수동 확인용 링크
        _ev_menu = [(b, ch_brands[b]["이벤트"]) for b in D.ISSUERS
                    if ch_brands.get(b, {}).get("이벤트")
                    and not ch_brands.get(b, {}).get("이벤트목록")]
        if _ev_menu:
            _chips = "".join(
                f'<a href="{e["링크"]}" target="_blank" style="text-decoration:none;'
                f'font-size:0.75rem;color:{MUTED};background:#F2F4F7;border:1px solid {LINE};'
                f'border-radius:20px;padding:4px 11px;margin:0 6px 6px 0;display:inline-block;">'
                f'<b style="color:{INK};">{b}</b> · {e["라벨"][:10]} ↗</a>'
                for b, e in _ev_menu)
            st.markdown(
                f'<div style="margin-top:14px;"><div style="font-size:0.72rem;color:{FAINT};'
                f'margin-bottom:6px;">이벤트 메뉴는 있으나 목록 자동 수집이 안 되는 브랜드 '
                f'({len(_ev_menu)}개) — 링크로 직접 확인</div>{_chips}</div>',
                unsafe_allow_html=True)

        # ── ③ 공식 유튜브 — 최신 영상 (썸네일 그리드)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("03", "공식 유튜브 — 최신 영상", f"{len(D.ISSUERS)}개 브랜드 채널 RSS 실시간 · 브랜드별 최신 1건")

        def yt_video_card(v: dict) -> str:
            views = f"{v['views']:,}회" if v["views"] else "조회수 비공개"
            return (
                f'<div class="yt-card"><a class="yt-real-thumb" href="{v["url"]}" target="_blank">'
                f'<img src="{v["thumbnail"]}" alt="thumbnail" loading="lazy">'
                f'<span class="yt-brand-chip">{v["brand"]}</span></a>'
                f'<div class="yt-body"><a class="yt-title" href="{v["url"]}" target="_blank">{v["title"]}</a>'
                f'<div class="yt-meta">{views} · {v["published"]}</div></div></div>'
            )

        # 카드 순서는 점유율 순(ISSUERS) — 딕셔너리 등록 순으로 두면 탭마다 순서가 달라진다
        latest = [youtube[b][0] for b in D.ISSUERS if youtube.get(b)]
        if latest:
            for row_start in range(0, len(latest), 5):       # 10개 브랜드 = 5열 × 2줄
                cols = st.columns(5, gap="medium")
                for col, v in zip(cols, latest[row_start : row_start + 5]):
                    col.markdown(yt_video_card(v), unsafe_allow_html=True)
                st.write("")
            all_videos = [v for vids in youtube.values() for v in vids]
            top_view = sorted(all_videos, key=lambda v: -v["views"])[:10]
            with st.expander("조회수 TOP 10 전체 보기"):
                for row_start in range(0, len(top_view), 5):
                    cols = st.columns(5, gap="medium")
                    for col, v in zip(cols, top_view[row_start : row_start + 5]):
                        col.markdown(yt_video_card(v), unsafe_allow_html=True)
            _yt_fail = getattr(D, "YOUTUBE_STATUS", {})
            if _yt_fail:
                st.caption(
                    "⚠ 수집 실패 " + ", ".join(f"{b}({e.split(':')[0]})" for b, e in _yt_fail.items())
                    + " — 유튜브 RSS 일시 제한입니다. 직전 성공분을 표시 중이며 잠시 후 자동 복구됩니다.")
        elif PAST:
            st.info(f"{sel_week}까지 올라온 영상이 보관본에 없습니다.")
        else:
            st.info("유튜브 수집에 실패했습니다 — RSS 일시 제한일 수 있습니다. "
                    "잠시 후 새로고침하면 복구됩니다.")

        # ── ③ 공식 블로그 — 최신 글 (브랜드별 묶음)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("04", "공식 블로그 — 최신 글", "브랜드별 최신 4건 · 네이버 블로그 RSS 실시간")
        # 제목은 한 줄로 가둔다. 예전엔 title[:44]로 잘라 '미국CPU반도체T'처럼 단어
        # 중간에서 끊겼고, 2줄로 흐른 카드끼리 높이가 어긋나 2열이 들쭉날쭉했다.
        # 날짜도 '2026-08-05'가 32번 반복돼 최신 여부가 안 읽혔다 → 상대 표기.
        def _days_ago(s) -> int | None:
            try:
                return (TODAY - dt.date.fromisoformat(str(s)[:10])).days
            except (ValueError, TypeError):
                return None

        if any(blogs.values()):
            bcols = st.columns(2, gap="large")
            for i, brand in enumerate(D.ISSUERS):
                posts = blogs.get(brand, [])[:4]
                # 7일 이내를 '이번 주'로 본다. 브랜드마다 게시 빈도가 달라 최신 4건만
                # 봐서는 누가 지금 활발한지 구분이 안 된다 — 건수를 헤더에 박는다.
                _ages = [(p, _days_ago(p["date"])) for p in posts]
                _n_fresh = sum(1 for _, d in _ages if d is not None and d <= 7)
                items = ""
                for p, _d in _ages:
                    _new = _d is not None and _d <= 7
                    _ago = ("—" if _d is None else "오늘" if _d <= 0
                            else "어제" if _d == 1 else f"{_d}일")
                    items += (
                        f'<a class="kw-link" href="{p["link"]}" target="_blank">'
                        f'<div class="kw-row" style="align-items:center;">'
                        f'<span style="flex:none;width:5px;height:5px;border-radius:50%;'
                        f'margin-right:9px;background:{BRAND if _new else "transparent"};"></span>'
                        f'<span class="kw-name" style="flex:1;min-width:0;overflow:hidden;'
                        f'text-overflow:ellipsis;white-space:nowrap;font-size:0.82rem;'
                        f'font-weight:{700 if _new else 500};color:{INK if _new else MUTED};">'
                        f'{p["title"]}</span>'
                        f'<span style="flex:none;font-size:0.72rem;color:{GRAY};'
                        f'white-space:nowrap;margin-left:10px;">{_ago}</span></div></a>')
                items = items or (f'<div style="font-size:0.75rem;color:{GRAY};'
                                  f'padding:4px 0;">수집 실패 또는 게시물 없음</div>')
                bcols[i % 2].markdown(
                    f'<div class="card" style="padding:10px 16px;margin-bottom:14px;">'
                    f'<div class="card-title" style="margin-bottom:2px;">{brand}'
                    f'<span style="font-size:0.7rem;font-weight:600;color:{FAINT};margin-left:9px;">'
                    f'{len(posts)}건 · 이번 주 {_n_fresh}건</span></div>{items}</div>',
                    unsafe_allow_html=True,
                )
        elif PAST:
            st.info(f"{sel_week}까지 올라온 글이 조회 범위에 없습니다 — 블로그 RSS는 최근 글만 줍니다.")
        else:
            st.info("블로그 수집에 실패했습니다. 네트워크 상태를 확인해주세요.")

        # ── ④ 운용사 뉴스 이슈 (외부 언론)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        _inews = load_issuer_news(NEWS_END)
        _in_fail = getattr(D, "ISSUER_NEWS_STATUS", {})
        _n_art = sum(len(v) for v in _inews.values())
        sub_header("05", "운용사 뉴스 이슈",
                   f"외부 언론이 다룬 브랜드 이슈 · 구글 뉴스 실시간 {_n_art}건")

        BRAND_ACCENT = {
            "KODEX": BRAND, "TIGER": "#E88D2A", "ACE": "#C0392B", "SOL": "#2E86C1",
            "HANARO": "#27AE60", "RISE": "#C89312", "PLUS": "#D9480F",
            "TIME": "#5B6478", "KIWOOM": "#B5006A", "1Q": "#00857C",
        }

        def issuer_news_card(issuer: str) -> str:
            arts = _inews.get(issuer, [])
            acc = BRAND_ACCENT.get(issuer, MUTED)
            if not arts:
                body = (f'<div style="font-size:0.76rem;color:{FAINT};padding:10px 0;">'
                        f'{"수집 실패" if issuer in _in_fail else "최근 기사 없음"}</div>')
            else:
                body = "".join(
                    f'<a href="{a["url"]}" target="_blank" style="display:block;'
                    f'text-decoration:none;padding:7px 0;'
                    f'border-top:{"1px solid " + LINE if i else "none"};">'
                    f'<div style="font-size:0.8rem;font-weight:600;color:{INK};'
                    f'line-height:1.45;">{a["title"][:60]}</div>'
                    f'<div style="font-size:0.68rem;color:{FAINT};margin-top:3px;">'
                    f'{a["source"]}{" · " + a["date"] if a["date"] else ""}</div></a>'
                    for i, a in enumerate(arts[:3]))
            return (
                f'<div class="card" style="padding:12px 16px;height:100%;'
                f'border-top:3px solid {acc};">'
                f'<div style="font-size:0.78rem;font-weight:800;color:{acc};'
                f'letter-spacing:.04em;margin-bottom:6px;">{issuer}</div>'
                f'{body}</div>')

        for row_start in range(0, len(D.ISSUERS), 5):
            row_cols = st.columns(5, gap="medium")
            for col, issuer in zip(row_cols, D.ISSUERS[row_start : row_start + 5]):
                col.markdown(issuer_news_card(issuer), unsafe_allow_html=True)
            st.write("")
        if _in_fail:
            st.caption("⚠ 수집 실패 " + ", ".join(_in_fail)
                       + " — 구글 뉴스 일시 제한입니다. 잠시 후 자동 복구됩니다.")

        # ── ⑤ 브랜드 검색량 (캠페인 → 관심 반응 확인)
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        live_badge = "실데이터" if datalab_live else "데모 — NAVER_CLIENT_ID/SECRET 설정 시 실데이터"
        sub_header("06", "브랜드 검색량 트렌드",
                   f"위 캠페인·콘텐츠가 실제 관심으로 이어졌는지 확인 · {live_badge}")
        fig_dl = go.Figure()
        palette = {
            "KODEX": NAVY, "TIGER": "#E88D2A", "ACE": "#C0392B", "SOL": "#2E86C1",
            "HANARO": "#27AE60", "RISE": "#C89312", "PLUS": "#D9480F", "TIME": "#7D8597",
            "KIWOOM": "#B5006A", "1Q": "#00857C",
        }
        for g in D.DATALAB_GROUPS:
            sub = datalab_df[datalab_df["group"] == g]
            fig_dl.add_trace(go.Scatter(
                x=sub["date"], y=sub["ratio"], name=g, mode="lines",
                line=dict(color=palette.get(g, "#888"), width=2.6 if g == "KODEX" else 1.6),
            ))
        fig_dl = base_layout(fig_dl, height=320)
        fig_dl.update_layout(yaxis_title="검색량 지수", legend=dict(orientation="h"))
        st.plotly_chart(fig_dl, use_container_width=True)
        st.caption(f"네이버 주간 검색량 · {len(D.DATALAB_GROUPS)}개 브랜드")
        with st.expander("산출 방법"):
            st.markdown(
                "- **브랜드 간 비교** — 데이터랩은 한 번에 5개까지만 비교하고, 값도 그 묶음의 "
                "최댓값을 100으로 둔 상대값입니다. 그래서 모든 묶음에 KODEX를 넣어 KODEX+4개씩 "
                "나눠 받고, 묶음마다 KODEX 값이 같아지도록 나머지를 비례해서 맞춥니다.\n"
                "- **검색어** — SOL(신한은행 앱)·PLUS·TIME처럼 일상 단어와 겹치는 브랜드는 "
                "ETF와 무관한 검색이 섞입니다. 이런 브랜드는 'SOL ETF'처럼 ETF를 붙인 검색어와 "
                "운용사 이름만 셉니다.")

# ──────────────────────────────────────────────
# ③ 마케팅 효과 측정 — DiD (KODEX 중심 재설계)
# ──────────────────────────────────────────────
with tab_did:
    st.write("")
    section_header(
        "STEP 3 · MEASURE",
        "마케팅 효과 측정 — DiD 인과분석",
        "이벤트를 집행한 주를 기준으로 처치군 KODEX ETF와 동일 테마 경쟁 ETF "
        "평균을 비교해 시장효과를 제거합니다.",
    )
    st.write("")

    # ── 처치 = 이벤트만. 이벤트는 리워드를 걸어 비용이 드는 판촉이고, 콘텐츠 푸시
    # (블로그 글·영상·상품 안내 배너)는 마케팅이지만 이벤트가 아니라 ②에 남긴다.
    # 이 탭은 '큰 비용이 실제 효과를 냈는가'를 보는 곳이므로 이벤트만 다룬다.
    _, _campaigns_dedup = kodex_campaigns(ch_data, youtube, blogs, netbuy_df)
    # 같은 ETF를 여러 채널에 집행하면 채널 수만큼 잡히지만, 순매수 시계열은 하나뿐이라
    # DiD는 상품당 한 번이면 된다.
    campaigns = [e for e in _campaigns_dedup if e["유형"] == D.EVENT]
    # 순매수 데이터에 있어도 이벤트 전 이력이 4주 미만이면(상장 직후) DiD를 낼 수 없다.
    # 미리 걸러 '분석 가능'으로 띄우지 않고, 02의 빈 대조군 칸도 보여 주지 않는다.
    _wk_all = [w for w in dict.fromkeys(netbuy_df["주차"]) if isinstance(w, str)]
    _pre_need = D.MIN_BASELINE_ACTIVE
    for e in campaigns:
        if e["분석가능"] and _wk_all:
            _w = e["주차"] if e["주차"] in _wk_all else _wk_all[-1]
            e["_pre"] = D.pre_history_weeks(netbuy_df, e["ETF"], _w)
            _l = netbuy_df.loc[netbuy_df["종목명"] == e["ETF"], "첫주차"].dropna()
            e["_listed"] = _l.iloc[0] if len(_l) else None
    usable = [e for e in campaigns if e["분석가능"] and e.get("_pre", 0) >= _pre_need]
    short = [e for e in campaigns if e["분석가능"] and e.get("_pre", 0) < _pre_need]

    CH_ICON = {"홈페이지": "#6B4FBB", "유튜브": "#C2333F", "블로그": "#1E7A55",
               "이벤트 보드": BRAND}

    def ev_row(e: dict) -> str:
        dot = CH_ICON.get(e["채널"], "#98A2B3")
        if not e["분석가능"]:
            right = f'<span style="font-size:0.68rem;color:{GRAY};">순매수 미연동</span>'
        elif e.get("_pre", 0) < _pre_need:
            _tag = "상장 직후 · " if e.get("_listed") else ""
            right = (f'<span style="font-size:0.68rem;color:{GRAY};">측정 불가 · {_tag}'
                     f'이력 {e.get("_pre", 0)}주(필요 {_pre_need}주)</span>')
        else:
            right = '<span style="font-size:0.68rem;font-weight:700;color:#1E7A55;">분석 가능</span>'
        name_color = INK
        return (
            f'<a class="kw-link" href="{e["링크"]}" target="_blank"><div class="kw-row" style="align-items:center;">'
            f'<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{dot};margin-right:9px;"></span>'
            f'<span style="font-size:0.7rem;font-weight:700;color:#475467;background:#F2F4F7;'
            f'border-radius:5px;padding:2px 7px;margin-right:9px;white-space:nowrap;">'
            + e["채널"]
            + '</span>'
            f'<span class="kw-name" style="flex:1;font-size:0.83rem;font-weight:700;color:{name_color};">{e["표기명"]}</span>'
            f'<span style="font-size:0.7rem;color:#98A2B3;margin-right:10px;white-space:nowrap;">{e["근거"]}</span>'
            f'<span style="font-size:0.75rem;color:#475467;margin-right:10px;white-space:nowrap;">{e["주차"]}</span>'
            f'{right}</div></a>'
        )

    sub_header("01", "측정 대상 이벤트")
    if campaigns:
        st.markdown(
            f'<div class="card" style="padding:8px 16px;">{"".join(ev_row(e) for e in campaigns[:8])}</div>',
            unsafe_allow_html=True)
    else:
        st.info("현재 진행 중인 KODEX 이벤트가 없습니다 — 이벤트가 시작되면 자동으로 효과 측정을 시작합니다.")
    st.write("")

    # 진행 중 KODEX 이벤트가 없으면 측정하지 않는다. 예전에는 KODEX 200을 임의로
    # 처치군으로 잡아 '수동 지정' DiD를 그렸는데, 캡처하면 실제 분석처럼 읽혀 뺐다.
    if not usable:
        if short:
            # 상장 직후가 아니라 수집 시작 직후일 수도 있다 — 과거 주차에서 7월 초를 고르면
            # 오래된 상품도 이력이 짧다. 이유를 갈라 쓴다.
            _why_short = ("대상 ETF가 상장 직후라" if any(e.get("_listed") for e in short)
                          else f"자금 흐름 수집이 {weeks[0]}부터라")
            st.info(f"진행 중인 이벤트의 {_why_short} 이벤트 전 자금 흐름 이력이 "
                    f"{_pre_need}주보다 짧아 측정할 수 없습니다 — 이력이 {_pre_need}주 쌓이면 "
                    "자동으로 측정을 시작합니다.")
        elif campaigns:
            st.info("진행 중인 이벤트의 대상 ETF가 순매수 데이터에 아직 없어 측정할 수 없습니다 — "
                    "다음 주간 수집에 반영되면 자동으로 측정을 시작합니다.")
    else:
        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("02", "분석 대상 지정", "처치군 ETF와 집행 주차 · 비교할 대조군")

        # ── 분석할 캠페인 선택 (처치 ETF + 개입 주차가 함께 결정된다)
        # 라벨은 ETF 이름만 — 개입 주차·채널은 아래 캡션과 01 목록에 이미 있다
        labels = [e["표기명"] for e in usable]
        pick = st.selectbox("분석할 마케팅 이벤트", labels,
                            help="선택한 이벤트의 ETF가 처치군이 되고, 그 이벤트를 집행한 주가 비교 기준 시점이 됩니다")
        ev = usable[labels.index(pick)]
        treat, event_week = ev["ETF"], ev["주차"]

        # 신규 상장 종목은 Δ를 낼 직전 주가 없어 주차=None 한 줄로 들어온다. 걸러내지
        # 않으면 아래 대체 주차가 None이 되고, 사유 문구의 '수집 구간'도 어긋난다.
        weeks_avail = [w for w in dict.fromkeys(netbuy_df["주차"]) if isinstance(w, str)]
        if event_week not in weeks_avail:   # 순매수 데이터에 없는 주차면 최신 주차로 대체
            event_week = weeks_avail[-1]

        _uni = universe_frame(netbuy_df)
        # 같은 종류·같은 기초지수라는 건 '그럴듯한 이유'일 뿐 검증이 아니다.
        # 개입 이전 구간에서 실제로 나란히 움직였는지 확인하고 그 결과로 채택한다.
        _diag, auto_controls, _, _pt = did_verified(netbuy_df, _uni, treat, event_week)
        ctrl_options = (sorted(_uni[_uni["운용사"] != "KODEX"]["종목명"].unique()) if _uni is not None
                        else sorted(n for n, _, i in D.ETF_UNIVERSE if i != "KODEX"))
        controls = st.multiselect(
            "대조군 — 자동 선정된 경쟁 ETF (수정 가능)",
            options=ctrl_options,
            default=auto_controls,
        )
        st.caption(f"처치군 **{treat}** · 이벤트 집행 **{event_week}**  (감지된 마케팅 집행 시점 기준)")
        if len(controls) == 1:
            # 같은 기초지수의 패시브만 쓰면 대조군이 1종만 남는 상품이 생긴다(예: 200타겟위클리커버드콜).
            # 1종이면 그 경쟁사가 같은 주에 자기 이벤트를 걸 때 희석 없이 오염된다.
            st.caption(f"⚠ 대조군이 **{controls[0]}** 1종입니다 — 이 경쟁사가 같은 주에 자체 "
                       "이벤트를 집행하면 결과가 오염될 수 있습니다. ② 채널 모니터링에서 "
                       "해당 운용사의 이벤트 유무를 확인하고 해석하세요.")

        # ── 평행추세 진단 — DiD의 가정이 성립하는지 보여준다
        if len(_diag):
            _V = {"양호": ("#1E7A55", "#EAF7EF"), "약함": ("#B0801F", "#FDF6E7"),
                  "부적합": (RED, "#FDECEB"), "검증 불가": (MUTED, "#F2F4F7")}
            _n_bad = int((_diag["판정"] == "부적합").sum())
            _n_untested = int((_diag["판정"] == "검증 불가").sum())
            _rows = ""
            for _, r in _diag.iterrows():
                _c, _bg = _V.get(r["판정"], (MUTED, "#F2F4F7"))
                _used = r["종목명"] in controls
                _corr = "—" if pd.isna(r["상관"]) else f'{r["상관"]:+.2f}'
                _rows += (
                    f'<tr style="opacity:{"1" if _used else "0.45"};">'
                    f'<td style="padding:6px 10px;font-size:0.82rem;">{r["종목명"]}</td>'
                    f'<td class="num" style="padding:6px 10px;font-size:0.82rem;">{_corr}</td>'
                    + '<td class="num" style="padding:6px 10px;font-size:0.82rem;">'
                    + ("—" if pd.isna(r["평행오차"]) else f'{r["평행오차"]:.2f}') + '</td>'
                    f'<td class="num" style="padding:6px 10px;font-size:0.82rem;">{r["순자산"]:,.0f}억</td>'
                    f'<td style="padding:6px 10px;text-align:right;">'
                    f'<span style="font-size:0.68rem;font-weight:700;color:{_c};background:{_bg};'
                    f'border-radius:4px;padding:2px 8px;">{r["판정"]}</span></td></tr>')
            _PV = {"양호": ("#1E7A55", "#EAF7EF"), "약함": ("#B0801F", "#FDF6E7"),
                   "부적합": (RED, "#FDECEB"), "검증 불가": (MUTED, "#F2F4F7")}
            _pc, _pbg = _PV.get(_pt["판정"], (MUTED, "#F2F4F7"))
            with st.expander(
                    f"평행추세 진단 — {_pt['판정']} · 대조군 {len(controls)}종 합산",
                    expanded=False):
                st.markdown(
                    f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;margin-bottom:12px;">'
                    f'DiD는 <b>"마케팅이 없었다면 처치군도 대조군과 같은 방향으로 움직였을 것"</b>을 가정합니다. '
                    f'이 가정은 <b>이벤트 집행 이전 DiD가 0 근처에서 안정적인가</b>로 직접 확인합니다 — '
                    f'집행 전부터 대조군보다 앞서 있었다면 그 차이는 마케팅 효과가 아니라 원래의 추세입니다.<br>'
                    f'DiD가 실제로 쓰는 <b>순자산 가중 합산 대조군</b>에 대해 재므로 검증 대상과 계산 대상이 같습니다.</div>'
                    + (f'<div style="display:flex;gap:10px;margin-bottom:14px;">'
                       f'<div style="flex:1;border:1px solid {LINE};border-radius:8px;padding:10px 12px;">'
                       f'<div style="font-size:0.66rem;color:{FAINT};font-weight:700;">집행 전 DiD 평균</div>'
                       f'<div style="font-size:1.05rem;font-weight:800;color:{INK};">{_pt["평균"]:+.2f}%p</div></div>'
                       f'<div style="flex:1;border:1px solid {LINE};border-radius:8px;padding:10px 12px;">'
                       f'<div style="font-size:0.66rem;color:{FAINT};font-weight:700;">주간 변동폭</div>'
                       f'<div style="font-size:1.05rem;font-weight:800;color:{INK};">±{_pt["표준편차"]:.2f}%p</div></div>'
                       f'<div style="flex:1;border:1px solid {_pbg};background:{_pbg};border-radius:8px;padding:10px 12px;">'
                       f'<div style="font-size:0.66rem;color:{FAINT};font-weight:700;">'
                       f'비율 (기준 {D.PRETREND_MAX:.2f} 이하)</div>'
                       f'<div style="font-size:1.05rem;font-weight:800;color:{_pc};">{_pt["비율"]:.2f} · {_pt["판정"]}</div>'
                       f'</div></div>'
                       if _pt["가능"] else
                       f'<div style="font-size:0.78rem;color:{MUTED};margin-bottom:12px;">'
                       f'{_pt["사유"]}</div>')
                    + (f'<div style="font-size:0.76rem;color:{MUTED};margin-bottom:10px;">{_pt["사유"]}</div>'
                       if _pt.get("사유") and _pt["가능"] else "")
                    + f'<div style="font-size:0.7rem;color:{FAINT};margin-bottom:6px;">'
                      f'아래 Δ상관은 후보별 참고 지표입니다 — 순유입은 종목 간 상관이 원래 낮아 '
                      f'채택 기준으로는 쓰지 않습니다.</div>'
                    f'<table class="sig-table"><thead><tr>'
                    f'<th>후보</th><th class="num">Δ상관</th><th class="num">평행오차</th>'
                    f'<th class="num">순자산</th><th style="text-align:right;">판정</th>'
                    f'</tr></thead><tbody>{_rows}</tbody></table>',
                    unsafe_allow_html=True)
                if _n_untested == len(_diag):
                    _why = next((r for r in _diag.get("사유", pd.Series(dtype=str)) if r), "")
                    st.info(f"평행추세를 검증할 수 없습니다 — {_why}\n\n"
                            "아래 DiD 값은 **가정이 확인되지 않은 상태**의 참고치입니다.")

        _w = (_uni.drop_duplicates("종목명").set_index("종목명")["순자산"].to_dict()
              if _uni is not None and "순자산" in _uni.columns else None)
        series = D.did_series(netbuy_df, treat, controls, weights=_w)
        # 측정 시점은 '집행 기간 안 가장 최근 주'다. 집행 시작 주만 재면 6월에 시작한
        # 이벤트가 10주 뒤에도 6월 값을 보고한다. ④와 같은 함수를 써서 두 탭이
        # 다른 숫자를 말하지 않게 한다.
        _end_wk = D.week_label_of(ev.get("종료") or "")
        sc = D.did_latest(netbuy_df, treat, controls, event_week,
                          end_week=_end_wk or None, weights=_w, week_order=weeks_avail)
        if not sc.get("available"):
            # 집행 전 구간이 없어 사건연구가 안 되는 건은 기존 경로로 사유를 받는다
            sc = D.did_score(series, event_week)
        measure_week = sc.get("week", event_week)

        st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
        sub_header("03", "진단 결과")

        d1, d2 = st.columns([7, 5], gap="large")
        with d1:
            # 처치군 + 대조군만 그린다. 예전에는 전 종목 유입강도 TOP N을 띄웠는데,
            # 선택한 캠페인과 무관한 목록이라 '진단 결과'라는 자리에 겉돌았다.
            # 같은 자리에 비교 대상만 두면 DiD 숫자가 왜 그 값인지 막대로 읽힌다.
            _cmp = [treat] + list(controls)
            # 차트는 측정 주 기준이어야 한다. 예전에는 사이드바에서 고른 주(wk)의
            # 값을 그리면서 제목엔 집행 주차를 적어, 둘이 다르면 제목이 거짓이 됐다.
            _mw = netbuy_df[netbuy_df["주차"] == measure_week].dropna(subset=["매수강도"])
            _cw = _mw[_mw["종목명"].isin(_cmp)].set_index("종목명")
            _rows_c = [(n, float(_cw.loc[n, "매수강도"]))
                       for n in _cmp if n in _cw.index and pd.notna(_cw.loc[n, "매수강도"])]
            if _rows_c:
                _rows_c.sort(key=lambda x: x[1])
                _names = [n for n, _ in _rows_c]
                _vals = [v for _, v in _rows_c]
                _colors = [NAVY if n == treat else "#D5DBE7" for n in _names]
                _aum = [float(_cw.loc[n, "순자산"]) if pd.notna(_cw.loc[n, "순자산"]) else 0
                        for n in _names]
                _flow = [float(_cw.loc[n, "순매수액"]) if pd.notna(_cw.loc[n, "순매수액"]) else 0
                         for n in _names]
                fig_cmp = go.Figure(go.Bar(
                    x=_vals, y=_names, orientation="h", marker_color=_colors,
                    text=[f"{v:+.2f}%" for v in _vals], textposition="outside", cliponaxis=False,
                    customdata=list(zip(_flow, _aum)),
                    hovertemplate="%{y}<br>유입강도 %{x:.2f}%"
                                  "<br>순유입 %{customdata[0]:,.0f}억"
                                  "<br>순자산 %{customdata[1]:,.0f}억<extra></extra>"))
                fig_cmp = base_layout(fig_cmp, height=max(300, len(_names) * BAR_ROW_PX + CHART_CHROME_PX))
                fig_cmp.update_layout(title=dict(
                    text=f"{measure_week} 처치군 vs 대조군 유입강도", font=dict(size=15)))
                _lo, _hi = min(_vals + [0]), max(_vals + [0])
                fig_cmp.update_xaxes(ticksuffix="%", range=[_lo * 1.3 - 1, _hi * 1.3 + 1])
                st.plotly_chart(fig_cmp, use_container_width=True)
                st.caption("진한 남색 = 처치군, 회색 = 대조군, "
                           "DiD는 Δ처치군에서 Δ대조군의 순자산 가중평균을 뺀 값")
            else:
                st.info(f"{measure_week}에 처치군·대조군의 유입 데이터가 없습니다.")

        with d2:
            st.markdown(
                f'<div style="font-size:0.9rem;font-weight:800;color:{INK};margin-bottom:8px;">'
                f'DiD 진단 <span style="font-size:0.72rem;color:{FAINT};font-weight:600;">'
                f'{D.BASELINE_WEEKS}주 베이스라인 대비</span></div>', unsafe_allow_html=True)
            # 베이스라인이 없으면 STEP 카드를 아예 그리지 않는다. 예전에는 같은 '측정 불가'가
            # 라벨·값·사유·문단·캡션·STEP1·STEP2로 일곱 번 반복됐다.
            no_baseline = sc.get("did") is None and sc.get("delta_treat") is None and sc.get("fallback")
            if no_baseline:
                _pw, _pn = sc.get("pre_weeks", 0), sc.get("pre_need", D.MIN_BASELINE_ACTIVE)
                # 사유는 셋이고, 뭉치면 앞뒤가 안 맞는 문장이 나온다. 한 줄씩 짧게.
                #   ① 상장이 이벤트와 같은 주 — '이전'이 아예 없다
                #   ② 상장이 수집 구간 안이라 이력이 짧다
                #   ③ 수집 구간이 이벤트 직전에 시작 — '이전'이 짧다
                _listed = netbuy_df.loc[netbuy_df["종목명"] == treat, "첫주차"].dropna()
                _listed = _listed.iloc[0] if len(_listed) else None
                if _listed == event_week:
                    _why = f'이 ETF는 이벤트와 같은 주(<b>{_listed}</b>)에 상장했습니다.'
                elif _listed:
                    _why = f'이 ETF는 <b>{_listed}</b>에 상장해 이벤트 앞이 {_pw}주뿐입니다.'
                else:
                    # '수집이 5월 4주부터라'는 그때 상장한 것처럼 읽힌다(실측 오해).
                    # 이 종목은 훨씬 전부터 있었고, 우리가 최근 N주만 받아오는 것뿐이다.
                    _first = weeks_avail[0] if weeks_avail else "?"
                    _why = (f'데이터를 최근 {len(weeks_avail)}주(<b>{_first}</b>~)만 모아 '
                            f'이벤트 앞이 {_pw}주뿐입니다.')
                st.markdown(
                    f'<div class="did-result" style="background:#5B6478;">'
                    f'<div class="did-result-label">측정 불가</div>'
                    f'<div class="did-result-val" style="font-size:1.2rem;">'
                    f'이벤트 집행 전 이력 {_pw}주 '
                    f'<span style="font-size:0.85rem;opacity:0.75;">(필요 {_pn}주)</span></div>'
                    f'<div class="did-result-note">DiD는 이벤트 전후를 비교합니다. '
                    f'{_why} 비교할 이전 기간이 부족해 측정하지 않습니다.</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                st.write("")
            else:
                s1c, s2c = st.columns(2)
                dt_v = sc.get("delta_treat")
                dc_v = sc.get("delta_ctrl")

                # 제목 자리에는 기호(Δ처치) 대신 '무엇을 잰 값인지'를 둔다 — 처치군은
                # 해당 ETF명, 대조군은 몇 종을 합쳤는지. 설명 줄도 계산식 대신 뜻을 쓴다.
                # 수식은 아래 'DiD 계산 방식' 접이식에 그대로 있다.
                def _flow(v):
                    return ("자금이 더 들어왔습니다" if v > 0 else
                            "자금이 덜 들어왔습니다" if v < 0 else "평소와 같았습니다")

                # 조사는 두 값의 부호가 같을 때만 '도'다. 처치군은 늘고 대조군은 준
                # 경우가 실제로 있어(실측 미국S&P500 처치 +0.02 / 대조 -0.11),
                # '도'로 고정하면 '경쟁 ETF도 덜 들어왔습니다'처럼 틀린 문장이 된다.
                def _sgn(v):
                    return 0 if v == 0 else (1 if v > 0 else -1)

                _josa = ("도" if dt_v is not None and dc_v is not None
                         and _sgn(dt_v) == _sgn(dc_v) else "는")

                s1c.markdown(
                    f'<div class="did-step"><div class="did-step-no">STEP 1 · 처치군</div>'
                    f'<div class="did-step-name">{treat[:22]}</div>'
                    f'<div class="did-step-val">{dt_v:+.2f}%p</div>'
                    f'<div class="did-step-desc">집행 전 {D.BASELINE_WEEKS}주 평균보다 '
                    f'{_flow(dt_v)}'
                    + (f' (집행 {sc["n_run"]}주 평균)' if sc.get("n_run", 0) > 1 else "")
                    + '</div></div>'
                    if dt_v is not None else
                    # 사유 없이 값만 비는 경우(선택 주차에 데이터 없음) — 포맷이 터지지 않게 막는다
                    (f'<div class="did-step"><div class="did-step-no">STEP 1 · 처치군</div>'
                     f'<div class="did-step-name">{treat[:22]}</div>'
                     f'<div class="did-step-desc">{event_week} 유입 데이터가 없어 '
                     f'산출 불가</div></div>'),
                    unsafe_allow_html=True,
                )
                s2c.markdown(
                    f'<div class="did-step"><div class="did-step-no">STEP 2 · 대조군</div>'
                    f'<div class="did-step-name">경쟁 ETF {len(controls)}종</div>'
                    f'<div class="did-step-val">{dc_v:+.2f}%p</div>'
                    f'<div class="did-step-desc">같은 기간 경쟁 ETF{_josa} {_flow(dc_v)}.<br>'
                    f'이는 마케팅과 무관한 시장 몫입니다</div></div>'
                    if dc_v is not None else
                    ('<div class="did-step"><div class="did-step-no">STEP 2 · 대조군</div>'
                     '<div class="did-step-name">대조군 없음</div>'
                     '<div class="did-step-desc">경쟁 ETF를 지정하면 시장효과가 제거됩니다</div></div>'),
                    unsafe_allow_html=True,
                )
                st.write("")
            if sc.get("did") is not None:
                score = sc.get("score")
                if score is not None:
                    # 판정 구간은 Z(표준편차 배수)에 직접 대응시킨다 — 50점 = 평소와 같음이 기준선
                    # 문장은 둘로 나눈다: 앞은 이 숫자가 무엇인지, 뒤는 그래서 어떻게 볼지.
                    # 판정만 던지면 '그래서 뭘 해야 하나'가 남는다.
                    z = sc["z"]
                    if z >= 1.65:
                        verdict, vcolor = "이례적으로 강함", "#2E9E62"
                        vsay = ("이벤트 효과가 뚜렷합니다. "
                                "같은 유형의 이벤트를 확대 검토할 근거가 됩니다.")
                    elif z >= 1.0:
                        verdict, vcolor = "평소보다 강함", "#7FE0A7"
                        vsay = ("이벤트 효과가 있었다고 볼 만합니다. 다만 한 주 값이라, "
                                "집행이 이어지는 동안 추이를 더 봐야 합니다.")
                    elif z >= 0.5:
                        verdict, vcolor = "다소 강함", "#B8E6C8"
                        vsay = ("평소 변동으로도 나올 수 있는 크기라, 이벤트 효과 여부에 대한 "
                                "판단을 유보합니다.")
                    elif z > -0.5:
                        verdict, vcolor = "평소와 차이 없음", "#C7CFDF"
                        vsay = ("평소 변동 범위 안입니다. 이 지표로는 이벤트 효과 여부를 "
                                "판정하기 어렵습니다.")
                    else:
                        verdict, vcolor = "평소보다 부진", "#9DB2D9"
                        vsay = ("평소보다 오히려 낮습니다 — 집행 주의 순유입이 평소만 못했습니다. "
                                "마케팅 방향성을 점검할 필요가 있습니다.")
                    # '평소'가 STEP 카드(직전 13주 평균)와 겹쳐 헷갈렸다. 여기서 재는 것은
                    # 수준이 아니라 'DiD가 평소 얼마나 출렁이는가'라 이름을 변동폭으로 나눈다.
                    # 평소 평균은 거의 항상 0 근처라 정보가 없어 뺐다.
                    _mtag = (f'{measure_week} · 집행 {sc["n_run"]}주차 · '
                             if sc.get("n_run") else "")
                    base_txt = (f'{_mtag}이 ETF의 평소 DiD 변동폭 ±{sc["base_std"]:.2f}%p '
                                f'(집행 이전 {sc["n_hist"]}주 기준)'
                                if sc.get("base_std") is not None else _mtag.rstrip(" ·"))
                    st.markdown(
                        f'<div class="did-result">'
                        f'<div class="did-result-label">DiD {sc["did"]:+.2f}%p · {base_txt}</div>'
                        f'<div class="did-result-val">{score:.0f}점 '
                        f'<span style="font-size:0.9rem;opacity:0.75;">/ 100 · {verdict}</span></div>'
                        f'<div class="score-track" style="position:relative;">'
                        f'<div class="score-fill" style="width:{score}%;background:{vcolor};"></div>'
                        f'<div style="position:absolute;left:50%;top:-3px;width:2px;height:calc(100% + 6px);'
                        f'background:rgba(255,255,255,0.85);"></div></div>'
                        f'<div style="display:flex;justify-content:space-between;font-size:0.6rem;opacity:0.6;margin-top:3px;">'
                        f'<span>0 · 평소보다 낮음</span><span>50 · 평소와 같음</span><span>100 · 평소보다 높음</span></div>'
                        # 국면 한계는 아래 'DiD 계산 방식 > 알고 쓰는 한계'에 있다.
                        # 점수 바로 밑에 두면 점수를 보자마자 의심하라는 말이 되고,
                        # 같은 내용이 화면에 세 번 나온다.
                        # 문장 순서: 어떻게 나온 점수인가 → 무슨 뜻인가 → 다음에 볼 것.
                        f'<div class="did-result-note">'
                        # 분모는 평균의 표준오차다. 예전 문구('평소 변동폭의 n배')는 판정을
                        # 한 주 → 집행 기간 평균으로 바꾸면서 계산과 어긋났다.
                        f'<b>평소보다 {abs(z):.1f}배만큼 {"높음" if z >= 0 else "낮음"} '
                        f'→ {score:.0f}점.</b> {vsay}</div></div>',
                        unsafe_allow_html=True,
                    )
                    with st.expander("점수 해석 기준"):
                        st.markdown(
                            f"""
    **점수는 "집행 기간 평균 DiD가 이 ETF의 평소보다 높은가"입니다.**
    절대적인 효과 크기가 아니라 **그 상품 기준의 상대 위치**입니다.

    마케팅이 없던 주에도 DiD는 출렁입니다. 그 출렁임의 폭을 잣대로 삼되,
    집행 주수가 쌓이면 평균이 안정되므로 잣대도 그만큼 좁힙니다
    (표준오차 = 평소 변동폭 ÷ √집행주수).

    - **50점 = 평소와 같음** (기준선). 0점이 아니라 50점이 "효과 없음"입니다.
    - 예를 들어 같은 +2%p라도 평소 ±0.3%p인 ETF에서는 높은 점수, ±7%p인 ETF에서는 낮은 점수입니다.

    | 점수 | 평소 대비 | 판정 | 의미 |
    |---|---|---|---|
    | 84점 이상 | 표준오차의 1.65배 이상 | 이례적으로 강함 | 이벤트 효과가 뚜렷함 |
    | 73~84점 | 1.0배 이상 | 평소보다 강함 | 효과가 있었다고 볼 만함 |
    | 62~73점 | 0.5배 이상 | 다소 강함 | 방향은 긍정, 단정은 이름 |
    | 38~62점 | ±0.5배 이내 | 평소와 차이 없음 | 판별 불가 |
    | 38점 미만 | −0.5배 이하 | 평소보다 부진 | 평소만 못함 |

    **주의** — 같은 이벤트 이전 {D.BASELINE_WEEKS}주에서 두 가지를 잽니다.
    **평소 수준**은 그 기간 유입강도의 평균으로, DiD 값 자체를 구할 때 씁니다.
    **평소 변동폭**은 그 기간 DiD 값들의 표준편차로, 이번 DiD가 큰지 판단할 때 씁니다.
                            """
                        )
                else:
                    st.markdown(
                        f'<div class="did-result"><div class="did-result-label">DiD (점수화 불가)</div>'
                        f'<div class="did-result-val">{sc["did"]:+.2f}%p</div>'
                        f'<div class="did-result-note">{sc["fallback"]}</div></div>',
                        unsafe_allow_html=True,
                    )
            elif sc.get("delta_treat") is not None:
                st.markdown(
                    f'<div class="did-result"><div class="did-result-label">DiD 수행 안 함 — 적합한 대조군 없음</div>'
                    f'<div class="did-result-val">Δ{sc["delta_treat"]:+.2f}%p</div>'
                    f'<div class="did-result-note">구성종목 겹침 {D.OVERLAP_MIN:.0f}% 기준을 넘는 경쟁 ETF가 '
                    f'없습니다. 비슷하지 않은 대조군으로 억지로 재는 대신 측정하지 않습니다 — '
                    f'위 Δ처치군는 시장효과가 제거되지 않은 참고값일 뿐, 마케팅 효과가 아닙니다.</div></div>',
                    unsafe_allow_html=True,
                )

        # ── 집행 후 주차별 DiD — 평균이 어떻게 나온 값인지 보여준다.
        # 예전에 뺐던 차트인데, 그때는 롤링 기준선이라 이벤트 전 막대가 0으로 모이지
        # 않아 읽을 수가 없었다. 지금은 기준선이 고정이고 판정이 평균이라, 이 그림이
        # '한 주만 보면 안 되는 이유'를 그대로 설명한다(실측 미국S&P500 10주:
        # 0점에서 100점까지 오간다).
        if sc.get("n_run", 0) > 1:
            _es3 = D.event_study(netbuy_df, treat, controls, event_week, weights=_w)
            _post3 = _es3[_es3["구간"] == "후"] if len(_es3) else []
            if len(_post3) > 1:
                fig_es = go.Figure(go.Bar(
                    x=[int(v) + 1 for v in _post3["상대주차"]], y=_post3["DiD"],
                    customdata=_post3["주차"],
                    marker_color=[NAVY if v > 0 else "#C7CFDF" for v in _post3["DiD"]],
                    hovertemplate="집행 %{x}주차 (%{customdata})<br>DiD %{y:+.2f}%p<extra></extra>"))
                fig_es.add_hline(y=float(_post3["DiD"].mean()), line_width=1.5,
                                 line_dash="dot", line_color=NAVY,
                                 annotation_text=f"평균 {_post3['DiD'].mean():+.2f}%p",
                                 annotation_position="top left",
                                 annotation_font=dict(size=11, color=NAVY))
                fig_es = base_layout(fig_es, height=200)
                fig_es.update_layout(
                    title=dict(text="집행 후 주차별 DiD", font=dict(size=14)),
                    margin=dict(l=10, r=10, t=36, b=10))
                fig_es.update_xaxes(title=dict(text="집행 주차", font=dict(size=11)), dtick=1)
                fig_es.update_yaxes(ticksuffix="%p")
                st.plotly_chart(fig_es, use_container_width=True)
                st.caption(
                    f"주차별로 크게 흔들려 한 주 값만으로는 판정할 수 없습니다 — "
                    f"점선이 판정에 쓰는 {len(_post3)}주 평균입니다. "
                    f"플러스 {int((_post3['DiD'] > 0).sum())}/{len(_post3)}주.")
            st.write("")

    # 계산 방식은 매번 읽을 것이 아니라 확인할 것 — 탭 맨 아래에 접어 둔다
    st.write("")
    with st.expander("DiD 계산 방식"):
        st.markdown(_did_method_html(), unsafe_allow_html=True)

# ──────────────────────────────────────────────
# ④ 주간 리포트 — 데이터 기반 인사이트
# ──────────────────────────────────────────────
with tab_report:
    st.write("")
    section_header(
        "STEP 4 · REPORT",
        "주간 마케팅 리포트",
        "①~③의 실데이터를 종합한 주간 브리핑입니다. 화면은 핵심 요약이며, 하단에서 전체 리포트를 PDF로 받을 수 있습니다.",
    )
    st.write("")

    # ── 리포트 컨텍스트 (실데이터 · 탭 간 의존 없이 자체 완결)
    _sb_all = SIGNAL
    rep_board = _sb_all.get("board", [])
    rep_kw, rep_articles, rep_news_live = load_news_mentions(NEWS_END)
    rep_search, rep_search_live = load_theme_search(LAB_ASOF)
    rep_blogs = blogs
    _ch = CHANNEL
    # ③과 같은 파이프라인 — 탭마다 따로 계산해 숫자가 어긋나던 것을 없앤다
    rep_events, _rep_all = kodex_campaigns(_ch, youtube, rep_blogs, netbuy_df)
    # 리포트가 말하는 '집행'도 ③과 같이 이벤트 기준 — 콘텐츠 푸시는 ②에서 본다
    rep_campaigns = [c for c in _rep_all if c["유형"] == D.EVENT]

    # 경쟁사 진행 중 이벤트 — 마감 임박순. 발행량 건수보다 '어디에 돈을 걸었나'가
    # 03이 답해야 할 질문이다. 종료일을 못 읽은 건(제목에 기간 표기가 없는 공지)은
    # 순서를 판단할 수 없어 뒤로 보낸다.
    _today = TODAY.isoformat()
    rival_events = []
    for _b in (_ch.get("brands") or []):
        for _e in (_b.get("이벤트목록") or []):
            if _b.get("브랜드") == "KODEX" or _e.get("상태") == "종료":
                continue
            rival_events.append({"브랜드": _b.get("브랜드", ""), "제목": _e.get("제목", ""),
                                 "시작": _e.get("시작", ""), "종료": _e.get("종료", ""),
                                 "상태": _e.get("상태", "")})
    rival_events.sort(key=lambda e: e["종료"] or "9999-99-99")

    _uni_r = universe_frame(netbuy_df)

    from collections import Counter as _C
    # 주간 리포트의 주차는 '이번 주'다. event_week는 ③에서 고른 캠페인의 개입
    # 주차라서, 6월에 시작한 이벤트를 고르면 7월 리포트가 6월로 찍혔다.
    # DiD 예시만 캠페인별 주차를 쓰고, 리포트 본문은 분석 주차를 따른다.
    report_week = sel_week
    stage_ct = dict(_C(r.get("단계", "관망") for r in rep_board))

    # WEEKLY SYNTHESIS 재료 — 시장(지수·자금)과 앞으로 할 마케팅(후보 변화)
    _rng = [x.strip() for x in (_sb_all.get("주간구간") or "").split("~")]
    mkt_week = load_index_week(*_rng) if len(_rng) == 2 and all(_rng) else {}
    # 테마별 순유입 — 파킹형(환율·통화)·채권·시장대표·기타는 '어느 테마로 갔나'가
    # 아니라 대기 자금·헤지라 뺀다(실측 11월 3주 환율·통화 +1.6조가 1위로 잡혔다).
    # 자금 흐름 — KRX 공식 분류의 주식형만, 공식 기초지수명별로 묶는다(인버스 제외).
    # 예전엔 상품명 키워드 테마로 묶어 확인할 수 없는 이름이 나왔다: '빅테크 +2,729억'의
    # 실체는 나스닥100 ETF(+2,835억)였고 이름에 '빅테크'가 든 ETF는 −37억이었다.
    # 또 '시장대표'를 빼느라 그 주 1위 S&P 500(+3,245억)이 문장에서 사라졌다(2026-12 1주).
    # 채권·MMF·혼합자산은 시장 방향보다 대기 자금이라 뺀다 — 공식 기초자산분류 기준.
    _ix: dict[str, float] = {}
    for _e in FLOWS.get("etfs", []):
        _k = D.krx_class(_e["종목명"])
        if not _k or _k.get("기초자산분류") != "주식" or "인버스" in (_k.get("추적배수") or ""):
            continue
        _lb = D.index_label(_k.get("기초지수명", ""))
        for _x in _e.get("주간", []):
            if _x.get("주차") == report_week and _lb:
                _ix[_lb] = _ix.get(_lb, 0) + (_x.get("순유입억") or 0)
    flow_index = [(k, v) for k, v in sorted(_ix.items(), key=lambda x: -x[1]) if v > 0][:2]
    # 후보 변화 — 같은 판정을 전주 국면에 돌려 지난주 후보와 비교한다
    _prev_cands, _ = D.expansion_marketing_candidates(
        [{**r, "단계": r.get("전주단계") or r.get("단계")} for r in BOARD],
        _marketed_now, _aum_now, _tv_now)
    _prev_set = {c["섹터"] for c in _prev_cands}
    _cur_set = {c["섹터"] for c in EXPANSION_CANDS}
    exp_new = [c["섹터"] for c in EXPANSION_CANDS if c["섹터"] not in _prev_set]
    exp_out = [c["섹터"] for c in _prev_cands if c["섹터"] not in _cur_set]
    ret_rows = sorted([r for r in rep_board if r.get("주간수익률") is not None],
                      key=lambda r: r["주간수익률"])
    top_up = [(r["섹터"], r["주간수익률"]) for r in ret_rows[-3:][::-1]]
    top_dn = [(r["섹터"], r["주간수익률"]) for r in ret_rows[:3]]
    n_sectors = len(rep_board) or 1
    n_dec = stage_ct.get("쇠퇴기", 0)
    regime = "쇠퇴 우위 시장" if n_dec >= n_sectors / 2 else "혼조 시장"

    # 집행 중인 KODEX 마케팅 — 규제 교차 경고(⑤)가 쓴다
    marketed_names = D.marketed_kodex(rep_events)

    # 브랜드 발행량
    # 자금 상위
    flow_top, flow_kodex = [], []
    if netbuy_live:
        _w = netbuy_df[netbuy_df["주차"] == report_week].dropna(subset=["매수강도"])
        _w = _w[_w["매수강도"] < 40]                      # 신규상장 왜곡 제외
        flow_top = [(r["종목명"], r["매수강도"]) for _, r in _w.nlargest(6, "매수강도").iterrows()]
        # 전체 상위만 실으면 KODEX 리포트에 경쟁사 상품만 뜬다(실측: 상위 4종이 전부
        # TIGER·RISE·ACE). '시장에서 어디로 갔나'와 '우리 것 중 어디로 갔나'를 함께 본다.
        _wk_kodex = _w[_w["운용사"] == "KODEX"] if "운용사" in _w.columns else _w.iloc[0:0]
        flow_kodex = [(r["종목명"], r["매수강도"])
                      for _, r in _wk_kodex.nlargest(5, "매수강도").iterrows()]

    # ③이 잰 이벤트를 전부 싣는다. 대표 1건만 보여주면 '이번 주 마케팅이 통했나'에
    # 답이 안 된다 — 어떤 건 통하고 어떤 건 아닌 게 이 섹션의 핵심 정보다.
    # 측정 못 한 건도 사유와 함께 남긴다(빠지면 집행 건수와 수가 안 맞는다).
    def _verdict_of(z):
        return ("이례적으로 강함" if z >= 1.65 else "평소보다 강함" if z >= 1.0 else
                "다소 강함" if z >= 0.5 else "평소와 차이 없음" if z > -0.5 else "평소보다 부진")

    # 주간 리포트는 '이번 주 어떤가'를 답하는 자리다. 집행 시작 주가 아니라
    # 이벤트 기간 안의 가장 최근 주를 잰다 — 6월에 시작한 이벤트를 6월 값으로
    # 보고하면 10주 전 숫자를 이번 주 결과처럼 읽게 된다(실측: 미국나스닥100이
    # 집행 첫 주 28점 / 최신 주 71점으로 결론이 뒤집힌다).
    # 기준선은 집행 전 13주로 고정하므로 어느 주를 재든 같은 '평소'와 비교된다.
    # 집행 시점 값과 시계열은 ③에서 본다.
    # 대조군 가중치 — 위 flow_top 계산의 _w(DataFrame)와 이름이 겹치지 않게 한다
    _wts = (_uni_r.drop_duplicates("종목명").set_index("종목명")["순자산"].to_dict()
            if _uni_r is not None and "순자산" in _uni_r.columns else None)
    did_all = []
    for e in rep_campaigns:
        _wk = e["주차"] if e["주차"] in weeks else weeks[-1]
        _row = {"name": e["표기명"], "channel": e["채널"], "week": _wk,
                "did": None, "score": None, "verdict": "", "reason": "", "n_run": 0}
        if not e["분석가능"]:
            _row["reason"] = "순매수 데이터 미연동"
            did_all.append(_row)
            continue
        _ctrls = D.control_group(e["ETF"], _uni_r) if _uni_r is not None else []
        _sx = D.did_latest(netbuy_df, e["ETF"], _ctrls, _wk,
                           end_week=D.week_label_of(e.get("종료") or "") or None,
                           weights=_wts, week_order=weeks)
        if not _sx.get("available"):
            _sx = D.did_score(D.did_series(netbuy_df, e["ETF"], _ctrls, weights=_wts), _wk)
        if _sx.get("did") is not None and _sx.get("score") is not None:
            _row.update(dt=_sx["delta_treat"], dc=_sx["delta_ctrl"], did=_sx["did"],
                        score=_sx["score"], week=_sx.get("week", _wk),
                        n_run=_sx.get("n_run", 0), n_pos=_sx.get("n_pos", 0),
                        did_last=_sx.get("did_last", _sx["did"]),
                        base_mean=_sx.get("base_mean"), base_std=_sx.get("base_std"),
                        std_err=_sx.get("std_err"), n_hist=_sx.get("n_hist"),
                        n_ctrl=len(_ctrls), verdict=_verdict_of(_sx["z"]))
        else:
            _row["reason"] = _sx.get("fallback") or "측정 불가"
        did_all.append(_row)
    # B — 확산기 섹터 마케팅 후보. 홈과 같은 목록을 쓴다 (탭 상단에서 한 번 계산)
    _n_exp = sum(1 for r in BOARD if r.get("단계") == "확산기")
    # 01 시장 국면은 국면 분포를 설명하는 문장이라 두 목록 모두 시그널 보드에서 뽑는다.
    # 예전에는 태동만 emerging_all(B섹션 '착수 판정을 통과한' 태동 섹터)을 써서, 착수
    # 대상이 없는 주에는 태동 섹터가 3개 있어도 "태동 국면은 없음"으로 찍혔다(10월 2주).
    emerging_names = ", ".join(r["섹터"] for r in rep_board if r.get("단계") == "태동기")
    expanding_names = ", ".join(r["섹터"] for r in rep_board if r.get("단계") == "확산기")

    # 신규 ETF 출시 후보 — 태동·확산 섹터에서 '경쟁사엔 있고 KODEX엔 없는' 세부 테마.
    # B가 "있는 상품을 밀까"라면 여기는 "없는 상품을 만들까".
    niche_all, niche_sectors = load_launch_niches(
        sel_week, PAST, _mtime("etf_flows.json"), _mtime("signal_board.json"),
        _mtime("signal_board_history.json"),
        _mtime("etf_holdings.json"), _mtime("etf_prices.json"))
    niche_go = [n for n in niche_all if n["판정"] == "출시 검토"]
    niche_watch = [n for n in niche_all if n["판정"] == "관찰"]
    niche_hold = [n for n in niche_all if n["판정"] == "보류"]
    niche_aff = [n for n in niche_all if n["판정"] == "계열 보유"]

    ctx = {
        "week": report_week, "asof": _sb_all.get("asof", ""), "issued": TODAY.isoformat(),
        "n_sectors": n_sectors, "n_kodex": len(kodex_list(netbuy_df)),
        "stage_counts": stage_ct, "regime": regime,
        "bench_ret": _sb_all.get("벤치주간수익률"),
        "top_up": top_up, "top_dn": top_dn,
        "campaigns": rep_campaigns, "rival_events": rival_events,
        "flow_top": flow_top, "flow_kodex": flow_kodex,
        "did_all": did_all,
        "emerging_names": emerging_names, "expanding_names": expanding_names,
        "expansion": EXPANSION_CANDS, "expansion_dropped": EXPANSION_DROPPED,
        "n_expanding": _n_exp, "aum_hurdle": D.AUM_MARKETABLE,
        "niche_go": niche_go, "niche_watch": niche_watch, "n_niche": len(niche_all),
        "n_niche_hold": len(niche_hold), "niche_sectors": niche_sectors, "niche_aff": niche_aff,
        "search": rep_search,
        "mkt_week": mkt_week, "flow_index": flow_index,
        "exp_new": exp_new, "exp_out": exp_out,
    }

    # ══════════ 헤드라인 ══════════
    _lead = RT.build_lead(ctx, polite=True)
    st.markdown(
        f'<div style="background:linear-gradient(135deg,#16244D,#1F3A6E);border-radius:12px;'
        f'padding:20px 24px;color:#fff;">'
        f'<div style="font-size:0.66rem;letter-spacing:.16em;font-weight:700;opacity:.75;">'
        f'WEEKLY SYNTHESIS · {report_week}</div>'
        f'<div style="font-size:0.95rem;line-height:1.75;margin-top:8px;">{_lead}</div></div>',
        unsafe_allow_html=True)
    st.write("")

    # ══════════ 국면 스트립 + KPI ══════════
    k1, k2 = st.columns([7, 5], gap="large")
    with k1:
        segs = [("태동기", "#4C6FC6"), ("확산기", "#2E7D5B"), ("과열기", "#C4362E"), ("쇠퇴기", "#7A8595")]
        bar = "".join(
            f'<span style="width:{stage_ct.get(s,0)/n_sectors*100:.1f}%;background:{c};display:flex;'
            f'align-items:center;justify-content:center;font-size:0.62rem;font-weight:700;color:#fff;">'
            f'{s[:2]+" "+str(stage_ct.get(s,0)) if stage_ct.get(s,0)/n_sectors > .10 else ""}</span>'
            for s, c in segs if stage_ct.get(s, 0))
        st.markdown(
            f'<div style="font-size:0.72rem;color:{GRAY};margin-bottom:5px;">'
            f'{n_sectors}개 섹터 국면 분포 · <b style="color:{INK};">{regime}</b></div>'
            f'<div style="display:flex;height:26px;border-radius:5px;overflow:hidden;'
            f'border:1px solid #E4E7EC;">{bar}</div>', unsafe_allow_html=True)
    with k2:
        _b = ctx["bench_ret"]
        kpis = [("KRX300 주간", f"{_b:+.1f}%" if _b is not None else "—", COOL if (_b or 0) < 0 else RED),
                ("집행 이벤트", f"{len(rep_campaigns)}건", INK),
                ("확산기 후보", f"{len(EXPANSION_CANDS)}건", "#2E7D5B")]
        cells = "".join(
            f'<div style="flex:1;text-align:center;"><div style="font-size:0.66rem;color:{GRAY};">{k}</div>'
            f'<div style="font-size:1.05rem;font-weight:800;color:{c};margin-top:2px;">{v}</div></div>'
            for k, v, c in kpis)
        st.markdown(f'<div style="display:flex;gap:8px;padding-top:14px;">{cells}</div>',
                    unsafe_allow_html=True)
    st.write("")

    # ══════════ A · B ══════════
    b1, b2 = st.columns(2, gap="large")
    with b1:
        sub_header("A", "확산기 섹터 마케팅 후보",
                   f"확산 {_n_exp}개 중 후보 {len(EXPANSION_CANDS)}건 · 거래대금 순")
        _hurdle = D.AUM_MARKETABLE
        _drop = " · ".join(f'{k} {len(v)}({"·".join(v)})' for k, v in EXPANSION_DROPPED.items())
        if EXPANSION_CANDS:
            _rows = ""
            for i, c in enumerate(EXPANSION_CANDS, 1):
                _tv = (f' · 거래대금 일평균 {c["거래대금억"]:,.0f}억'
                       if c.get("거래대금억") is not None else "")
                _tag = (f'<span style="font-size:0.66rem;font-weight:800;color:{MUTED};'
                        f'background:#F2F4F7;border-radius:20px;padding:2px 9px;'
                        f'white-space:nowrap;">집행 중</span>' if c["집행중"] else "")
                _rows += (
                    f'<div style="padding:9px 0;border-bottom:1px solid #F0F2F7;">'
                    f'<div style="display:flex;align-items:center;gap:10px;">'
                    f'<span style="font-size:0.74rem;font-weight:800;color:#B0801F;'
                    f'background:#FDF6E7;border-radius:50%;width:22px;height:22px;'
                    f'display:inline-flex;align-items:center;justify-content:center;">{i}</span>'
                    f'<span style="font-size:0.86rem;font-weight:700;color:{INK};">{c["섹터"]}</span>'
                    f'{_tag}<span style="flex:1;"></span>'
                    f'<span style="font-size:0.74rem;color:{MUTED};white-space:nowrap;">{c["kodex"]}</span></div>'
                    f'<div style="font-size:0.72rem;color:{FAINT};margin-top:3px;padding-left:32px;">'
                    f'순자산 {c["순자산억"]:,.0f}억{_tv}</div></div>')
            st.markdown(
                f'<div class="card" style="padding:6px 18px 12px;">{_rows}'
                + (f'<div style="font-size:0.7rem;color:{FAINT};margin-top:8px;">제외 — {_drop}</div>'
                   if _drop else "")
                + '</div>', unsafe_allow_html=True)
        else:
            st.markdown(
                f'<div class="card"><div style="font-size:0.82rem;color:{MUTED};line-height:1.6;">'
                + (f'확산 {_n_exp}개 섹터 중 KODEX 상품 순자산이 {_hurdle:,.0f}억을 넘는 곳이 없습니다.'
                   f'<br><span style="font-size:0.74rem;color:{FAINT};">제외 — {_drop}</span>'
                   if _n_exp else '이번 주 확산 국면 섹터가 없습니다.')
                + '</div></div>', unsafe_allow_html=True)
        # 기준은 매번 읽을 것이 아니라 확인할 것 — 접어 둔다
        with st.expander("후보 기준"):
            st.markdown(
                criteria_list(
                    "후보 기준 — 둘 다 충족",
                    [
                        ("국면이 확산기",
                         "마케팅이 바꿀 수 있는 건 '어느 브랜드를 사느냐'입니다. 태동기에는 그 테마를 "
                         "사려는 투자자가 아직 없고, 확산기에는 테마를 정한 투자자가 KODEX와 경쟁 "
                         "상품 사이에서 고르고 있습니다."),
                        (f"KODEX 상품 순자산 {_hurdle:,.0f}억 이상",
                         f"운용보수는 순자산에 비례합니다. 총보수 0.15~0.45%면 "
                         f"{_hurdle:,.0f}억에서 연 {_hurdle*0.0015:.1f}~{_hurdle*0.0045:.1f}억이고, "
                         f"캠페인으로 순자산을 50% 키워도 증분은 "
                         f"연 {_hurdle*0.00075:.1f}~{_hurdle*0.00225:.1f}억입니다. "
                         f"이보다 작으면 캠페인비를 회수하기 어렵습니다."),
                    ],
                    footer=("순서는 KODEX 상품의 최근 20거래일 평균 거래대금이 큰 순입니다. "
                            "후보를 제안하는 단계라 조건을 더 얹지 않고, 몇 건을 집행할지는 "
                            "예산에 맞춰 정합니다. 이미 마케팅 중인 상품은 <b>집행 중</b>으로 표시합니다.")),
                unsafe_allow_html=True)
    with b2:
        _n_tsec = len(niche_sectors)
        sub_header("B", "신규 ETF 출시 후보",
                   f"태동·확산 {_n_tsec}개 섹터 · KODEX에 없는 세부 테마 {len(niche_all)}건 중 "
                   f"출시 검토 {len(niche_go)}건")

        def _niche_card(d: dict) -> str:
            _c, _bg = "#B0801F", "#FDF6E7"
            _rate = f' · 규모의 {d["유입률"]:.0%}' if d["유입억"] > 0 else ""
            _near = d["최근접KODEX"].split(" · ") if d["최근접KODEX"] else ["없음", ""]
            _peers = " / ".join(f'{x["종목명"]} {x["순자산억"]:,.0f}억' for x in d["상품"][:4])

            def _cell(k, v, sub):
                return (f'<div style="flex:1;min-width:120px;">'
                        f'<div style="font-size:0.64rem;color:{FAINT};font-weight:700;">{k}</div>'
                        f'<div style="font-size:0.86rem;font-weight:800;color:{INK};margin-top:2px;">{v}</div>'
                        f'<div style="font-size:0.68rem;color:{MUTED};">{sub}</div></div>')
            return (
                f'<div class="card" style="padding:14px 18px;margin-bottom:12px;border-left:3px solid {_c};">'
                f'<div style="display:flex;align-items:baseline;gap:9px;flex-wrap:wrap;">'
                f'<span style="font-size:0.62rem;font-weight:800;color:{FAINT};letter-spacing:.1em;">'
                f'{d["섹터"]} · {d["국면"]}</span>'
                f'<span style="font-size:1rem;font-weight:800;color:{INK};">{d["가칭"]}'
                f'<span style="font-size:0.72rem;color:{FAINT};font-weight:600;"> (가칭)</span></span>'
                f'<span style="margin-left:auto;font-size:0.66rem;font-weight:800;color:{_c};'
                f'background:{_bg};border-radius:20px;padding:3px 10px;white-space:nowrap;">'
                f'{d["판정"]}</span></div>'
                f'<div style="display:flex;gap:20px;flex-wrap:wrap;margin-top:11px;padding:10px 0;'
                f'border-top:1px solid {LINE};border-bottom:1px solid {LINE};">'
                + _cell("시장 규모", f'{d["시장규모억"]:,.0f}억', f'경쟁 {len(d["상품"])}종이 모은 순자산')
                + _cell(f"최근 {D.NICHE_FLOW_WEEKS}주 순유입", f'{d["유입억"]:+,.0f}억',
                        f'지금도 돈이 들어오는가{_rate}')
                + _cell("가장 가까운 KODEX", _near[1] or "—", _near[0])
                + '</div>'
                f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.6;margin-top:10px;">{d["근거"]}.</div>'
                f'<div style="font-size:0.68rem;color:{FAINT};margin-top:8px;">경쟁 상품 · {_peers}</div>'
                '</div>')

        if niche_go:
            st.markdown(_niche_card(niche_go[0]), unsafe_allow_html=True)
            if len(niche_go) > 1:
                with st.expander(f"더보기 {len(niche_go) - 1}건"):
                    for d in niche_go[1:]:
                        st.markdown(_niche_card(d), unsafe_allow_html=True)
        else:
            st.markdown(
                f'<div class="card"><div style="font-size:0.82rem;color:{MUTED};line-height:1.6;">'
                + (f'태동·확산 {_n_tsec}개 섹터에서 KODEX에 없는 세부 테마 {len(niche_all)}건을 '
                   f'찾았지만 출시 기준을 넘는 곳은 없습니다.' if niche_all else
                   (f'태동·확산 {_n_tsec}개 섹터의 경쟁 상품은 모두 KODEX에 비슷한 상품이 있습니다.'
                    if _n_tsec else '이번 주 태동·확산 국면 섹터가 없습니다.'))
                + '</div></div>', unsafe_allow_html=True)
        # 후보에서 빠진 곳 — '사유 — 섹터: 숫자' 한 형식으로, 사유 이름은 리포트 '제외' 줄과 같게.
        # 가칭(예: K바이오액티브)은 실제 상품(TIME K바이오액티브)과 헷갈려 쓰지 않는다.
        def _grp(d):
            ps = sorted(d.get("상품") or [], key=lambda x: -(x.get("순자산억") or 0))
            if len(ps) <= 1:
                return f'{ps[0]["종목명"] if ps else d["대표"]} {d["시장규모억"]:,.0f}억'
            # 상품별 금액까지 쓰면 길다 — 가장 큰 상품 이름만 남겨 어떤 테마인지 알아보게 한다
            return f'{ps[0]["종목명"]} 등 {len(ps)}종 {d["시장규모억"]:,.0f}억'
        _out = []
        for d in niche_watch:       # 규모는 되는데 돈이 안 들어오는 곳 — 흐름이 돌면 바로 후보가 된다
            _out.append(f'· 자금 유입 없음 — {d["섹터"]}: {_grp(d)}, '
                        f'{D.NICHE_FLOW_WEEKS}주 순유입 {d["유입억"]:+,.0f}억')
        for d in niche_aff:
            _out.append(f'· 계열사 운용 중 — {d["섹터"]}: {_grp(d)}, '
                        f'{d["계열상품"]} {d["계열순자산억"]:,.0f}억'
                        + (f'과 {d["계열유사"]}' if d.get("계열유사") else ""))
        if niche_hold:
            _out.append(f'· 시장 규모 {D.GAP_MARKET_VIABLE:,.0f}억 미만 — {len(niche_hold)}건')
        st.markdown(
            f'<div style="font-size:0.72rem;color:{FAINT};margin-top:6px;line-height:1.7;">'
            + (f'<b>후보에서 뺀 곳</b><br>' + "<br>".join(_out) + '<br><br>' if _out else "")
            + '출시 전 추종 지수와 구성종목은 담당자 확인이 필요합니다.</div>', unsafe_allow_html=True)
        with st.expander("출시 판정 기준"):
            st.markdown(
                criteria_list(
                    "출시 검토 기준 — 순서대로 거른다",
                    [
                        ("국면이 태동기·확산기인 섹터",
                         "지수 산출과 상장 승인에 3~6개월이 걸립니다. 지금 태동·확산인 섹터라야 "
                         "상장 시점에 수요가 남아 있습니다."),
                        (f"KODEX 어느 상품과도 구성종목이 {D.NICHE_SAME_AS_KODEX:.0f}% 이상 겹치지 않는 경쟁 상품",
                         f"구성종목의 {D.NICHE_MEMBER_MIN:.0f}% 이상이 그 섹터 종목인 경쟁 상품 중, "
                         "KODEX에 사실상 같은 상품이 없는 것만 남깁니다. 커버드콜은 커버드콜끼리 "
                         "비교하고, 해외 상품은 구성종목 대신 일별 수익률 상관(0.95)으로 봅니다. "
                         "서로 겹치는 경쟁 상품은 하나의 세부 테마로 묶습니다."),
                        ("계열사 KoAct가 같은 테마를 운용하지 않을 것",
                         "삼성액티브자산운용(KoAct)은 삼성자산운용에서 분할된 계열사로 액티브 ETF를 "
                         "냅니다. 묶음 안 상품 하나라도 KoAct 상품과 구성종목이 "
                         f"{D.NICHE_SAME_AS_KODEX:.0f}% 이상 겹치면(해외는 수익률 상관 0.95 이상) "
                         "그룹이 이미 그 테마를 운용 중이라 후보에서 뺍니다. 두 회사는 지금도 "
                         "KoAct 주력(코스닥·바이오헬스케어·밸류업 액티브)을 KODEX로 내지 않았습니다."),
                        (f"시장 규모 {D.GAP_MARKET_VIABLE:,.0f}억 이상 + 최근 {D.NICHE_FLOW_WEEKS}주 순유입 플러스",
                         "경쟁사가 실제로 모은 돈(규모)과 지금도 들어오는 돈(순유입)을 함께 봅니다. "
                         "KODEX는 같은 지수에 늦게 들어가도 점유율이 높아(경쟁사보다 늦게 상장한 "
                         "15개 상품의 현재 점유율 중앙값 66%) 이 정도 시장이면 검토할 만합니다."),
                    ],
                    footer=("규모는 되는데 자금이 들어오지 않으면 <b>관찰</b>, 규모가 작으면 "
                            "<b>보류</b>입니다. 경쟁사도 없는 빈 테마는 아직 대상이 아닙니다 — "
                            "테마별 핵심 종목 목록을 정한 뒤 따로 판정합니다.")),
                unsafe_allow_html=True)
    st.write("")

    # ══════════ DiD 요약 — ③이 잰 이벤트 전 건 ══════════
    if did_all:
        _n_ok = sum(1 for r in did_all if r["did"] is not None)
        sub_header("C", "이벤트 효과 검증",
                   f"집행 {len(did_all)}건 중 측정 {_n_ok}건 · 집행 기간 평균 기준")
        _rows = ""
        for r in did_all:
            if r["did"] is None:
                _rows += (
                    f'<div class="kw-row" style="align-items:center;">'
                    f'<span class="kw-name" style="flex:1;min-width:0;overflow:hidden;'
                    f'text-overflow:ellipsis;white-space:nowrap;font-size:0.83rem;'
                    f'font-weight:600;color:{MUTED};">{r["name"]}</span>'
                    f'<span style="font-size:0.72rem;color:{GRAY};white-space:nowrap;'
                    f'margin:0 10px;">{r["week"]}</span>'
                    f'<span style="font-size:0.72rem;color:{FAINT};white-space:nowrap;'
                    f'flex:none;">{r["reason"]}</span></div>')
                continue
            _vc = ("#2E9E62" if r["score"] >= 73 else NAVY if r["score"] >= 62
                   else MUTED if r["score"] >= 38 else "#7A8595")
            _rows += (
                f'<div class="kw-row" style="align-items:center;">'
                f'<span class="kw-name" style="flex:1;min-width:0;overflow:hidden;'
                f'text-overflow:ellipsis;white-space:nowrap;font-size:0.83rem;'
                f'font-weight:700;color:{INK};">{r["name"]}</span>'
                f'<span style="font-size:0.72rem;color:{GRAY};white-space:nowrap;'
                f'margin:0 10px;">집행 {r["n_run"]}주 평균</span>'
                f'<span style="font-size:0.8rem;color:{NAVY};white-space:nowrap;'
                f'min-width:74px;text-align:right;">DiD <b>{r["did"]:+.2f}%p</b></span>'
                f'<span style="font-size:0.82rem;font-weight:800;color:{_vc};'
                f'white-space:nowrap;min-width:44px;text-align:right;">{r["score"]:.0f}점</span>'
                f'<span style="font-size:0.74rem;color:{_vc};white-space:nowrap;'
                f'min-width:96px;text-align:right;">{r["verdict"]}</span></div>'
                # 이번 주 값은 참고로만 — 판정은 평균이 한다
                + (f'<div style="font-size:0.68rem;color:{FAINT};padding:0 2px 6px;">'
                   f'이번 주 {r["did_last"]:+.2f}%p · 플러스 {r["n_pos"]}/{r["n_run"]}주</div>'
                   if r.get("n_run", 0) > 1 else ""))
        st.markdown(f'<div class="card" style="padding:6px 18px 10px;">{_rows}</div>',
                    unsafe_allow_html=True)
        # 계산 방식은 ③에서 설명했다. 여기서는 '이 숫자를 어떻게 읽나'만 적는다.
        # 줄은 주제로 가른다 — 앞줄은 DiD, 뒷줄은 점수. 판정 방식을 뒤에 붙이면
        # 짧은 문장 하나가 매달려 남는다.
        st.caption("DiD가 양수면 같은 기간 경쟁 ETF보다 자금이 더 들어왔다는 뜻입니다. "
                   "한 주 값은 크게 출렁여 집행 기간 평균으로 판정합니다.  \n"
                   "점수는 그 값이 이 ETF의 평소보다 높은지 낮은지를 0~100으로 옮긴 "
                   "값으로, 50점이 보통이고 73점보다 높아야 이벤트 효과가 있었다고 "
                   "볼 만합니다.")
        st.write("")

    # ══════════ PDF 내보내기 ══════════
    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    sub_header("PDF", "전체 리포트 내려받기", "화면 요약보다 자세한 5개 섹션 전체 리포트")
    st.markdown(
        f'<div style="font-size:0.76rem;color:{MUTED};margin-bottom:10px;">'
        f'내려받은 파일을 열어 <b>인쇄(⌘/Ctrl+P) → PDF로 저장</b>하면 A4 리포트가 만들어집니다.</div>',
        unsafe_allow_html=True)
    try:
        _html = RT.render_report(ctx)
        st.download_button(
            "📄 주간 리포트 내려받기 (HTML → 인쇄 시 PDF)",
            _html.encode("utf-8"),
            file_name=f"KODEX_주간마케팅리포트_{TODAY.isoformat()}.html",
            mime="text/html",
            type="primary",
        )
        with st.expander("리포트 미리보기"):
            st.components.v1.html(_html, height=760, scrolling=True)
    except Exception as _e:
        st.error(f"리포트 생성 실패: {type(_e).__name__} — {_e}")

    st.caption("ⓘ 시장·자금·캠페인은 실데이터(KRX·네이버·구글·RSS)입니다. 국면별 액션은 규칙 기반 제안이며, "
               "순환/성장 판단과 출시 가능성 검증은 담당자 몫입니다.")

# ──────────────────────────────────────────────
# ⑤ 규제 동향 — 금융위 보도자료·입법예고 + 규제 뉴스
# ──────────────────────────────────────────────
with tab_reg:
    st.write("")
    section_header(
        "STEP 5 · REGULATION",
        "금융 규제 동향",
        "금융위원회 보도자료·입법예고와 규제 뉴스를 수집해 ETF·자본시장 관련 건만 추립니다. "
        "집행 중인 마케팅과 겹치는 규제는 상단에 경고로 띄웁니다.",
    )
    st.write("")

    _rule_sig = (getattr(D, "REG_RELEVANT", None).pattern if hasattr(D, "REG_RELEVANT") else "") \
        + "|" + (getattr(D, "REG_EXCLUDE", None).pattern if hasattr(D, "REG_EXCLUDE") else "")
    # 반환 형태가 (목록, 출처별 상태)로 바뀌어 캐시 키에 버전을 섞는다
    regs, reg_status = load_regulations(_rule_sig + "|v2-paged")
    regs = upto(regs)
    reg_news = upto(load_regulation_news(NEWS_END))
    rel = [r for r in regs if r["관련"]]

    # ── 집행 중 마케팅 × 규제 교차 경고
    _rev_names = marketed_names if "marketed_names" in dir() else []
    alerts = []
    for r in rel:
        for nm in _rev_names:
            core = re.sub(r"^KODEX\s*", "", nm)
            toks = [t for t in re.findall(r"[가-힣A-Za-z0-9]{3,}", core)][:2]
            if toks and any(t in r["제목"] for t in toks):
                alerts.append((r, nm))
                break
    if alerts:
        for r, nm in alerts[:3]:
            st.warning(
                f"**집행 중 마케팅과 겹치는 규제** — {r['유형']} · {r['date'] or '날짜미상'}\n\n"
                f"[{r['제목']}]({r['링크']})\n\n"
                f"현재 **{nm}** 마케팅을 집행 중입니다. 규제 방향을 확인한 뒤 메시지·집행 강도를 재검토하세요.")
        st.write("")

    c1, c2 = st.columns([7, 5], gap="large")
    with c1:
        sub_header("01", "금융위 보도자료 · 입법예고")
        # 수집 실패와 '수집은 됐으나 관련 건 없음'을 구분해서 보여준다
        _failed = [k for k, v in reg_status.items() if v.get("오류")]
        _parts = " · ".join(
            f'{k.replace("·규정변경", "")} {v["수집"]}건'
            + (f' <span style="color:{RED};">수집 실패</span>' if v.get("오류") else "")
            for k, v in reg_status.items())
        st.markdown(
            f'<div style="font-size:0.76rem;color:{MUTED};margin-bottom:10px;">'
            f'{_parts} 수집 → ETF·자본시장 관련 '
            f'<b style="color:{INK};">{len(rel)}건</b> (정책펀드·기금 등은 제외)</div>',
            unsafe_allow_html=True)
        for _k in _failed:
            st.error(f"**{_k} 수집 실패** — {reg_status[_k]['오류']}\n\n"
                     "금융위 사이트 응답이 없거나 페이지 구조가 바뀐 경우입니다. "
                     "아래 목록에는 이 게시판 건이 빠져 있습니다.")
        if rel:
            KIND_C = {"법률": "#B5321F", "시행령": "#1B4DE4", "규정·고시": "#6B4FBB",
                      "정책방안": "#B0801F", "기타": "#5C6572"}
            _today_s = TODAY.isoformat()
            rows = ""
            for r in rel[:10]:
                c = KIND_C.get(r["유형"], "#5C6572")
                # 입법예고는 의견제출 마감일이 핵심 — 진행 중이면 강조
                per = r.get("예고기간", "")
                if per:
                    end = per.split("~")[-1].strip()
                    open_now = end >= _today_s
                    right = (f'<span style="font-size:0.68rem;font-weight:700;'
                             f'color:{"#B5321F" if open_now else GRAY};white-space:nowrap;">'
                             f'{"의견접수 중" if open_now else "예고 종료"} · ~{end}</span>')
                else:
                    right = (f'<span style="font-size:0.7rem;color:{GRAY};white-space:nowrap;">'
                             f'{r["date"] or "—"}</span>')
                rows += (
                    f'<a class="kw-link" href="{r["링크"]}" target="_blank">'
                    f'<div class="kw-row" style="align-items:center;">'
                    f'<span style="font-size:0.66rem;font-weight:800;color:#fff;background:{c};'
                    f'border-radius:4px;padding:2px 7px;margin-right:9px;white-space:nowrap;'
                    f'min-width:58px;text-align:center;">{r["유형"]}</span>'
                    f'<span class="kw-name" style="flex:1;font-size:0.83rem;">{r["제목"][:56]}</span>'
                    f'<span style="margin-left:8px;">{right}</span></div></a>')
            st.markdown(f'<div class="card" style="padding:8px 16px;">{rows}</div>',
                        unsafe_allow_html=True)
            # 관련 건이 10건을 넘으면 나머지도 볼 수 있어야 한다 (예전엔 무관 건만 노출됐다)
            if len(rel) > 10:
                with st.expander(f"관련 건 나머지 {len(rel) - 10}건 보기"):
                    for r in rel[10:]:
                        st.markdown(f"- [{r['제목']}]({r['링크']})  ·  {r['유형']} · "
                                    f"{r.get('예고기간') or r['date'] or '날짜미상'}")
            with st.expander(f"관련도 낮은 나머지 {len(regs) - len(rel)}건 보기"):
                for r in [x for x in regs if not x["관련"]][:20]:
                    st.markdown(f"- [{r['제목']}]({r['링크']})  ·  {r['출처']}")
        elif _failed:
            st.info("수집에 실패해 표시할 항목이 없습니다 — 위 오류를 확인하세요.")
        else:
            st.info(f"게시판 {sum(v['수집'] for v in reg_status.values())}건을 수집했지만 "
                    "그중 ETF·자본시장 관련 건이 없습니다 — 수집 실패가 아니라 "
                    "해당 기간에 관련 발표가 없었다는 뜻입니다.")
        st.caption("금융위원회 보도자료 3페이지·입법예고/규정변경예고 6페이지 실시간 수집 (1시간 캐시) · "
                   "입법예고는 건수가 적고 자본시장 관련이 뒤쪽까지 흩어져 있어 더 깊이 봅니다 · "
                   "날짜는 첨부파일명 기준이라 일부는 미상으로 표시됩니다.")
    with c2:
        sub_header("02", "규제 관련 보도")
        if reg_news:
            rows = "".join(
                f'<a class="kw-link" href="{n["링크"]}" target="_blank"><div class="kw-row">'
                f'<span class="kw-name" style="flex:1;font-size:0.8rem;">{n["제목"][:52]}</span>'
                f'<span style="font-size:0.7rem;color:{GRAY};white-space:nowrap;">{n["date"]}</span>'
                f'</div></a>' for n in reg_news[:8])
            st.markdown(f'<div class="card" style="padding:8px 16px;">{rows}</div>',
                        unsafe_allow_html=True)
        else:
            st.info("규제 뉴스를 불러오지 못했습니다.")
        st.caption("구글 뉴스 RSS · 보도자료가 놓친 건을 보완합니다.")

    # ── 근거 법령 현황 (국가법령정보센터 OpenAPI)
    st.markdown('<hr class="sec-divider">', unsafe_allow_html=True)
    sub_header("03", "근거 법령 현황", "국가법령정보센터 · 발표가 아니라 시행일 기준")
    st.markdown(
        f'<div style="font-size:0.76rem;color:{MUTED};line-height:1.65;'
        f'border-left:3px solid {BRAND};background:{BRAND_SOFT};'
        f'padding:8px 12px;border-radius:0 6px 6px 0;margin-bottom:12px;">'
        f'보도자료는 <b>발표</b>를 보여주지만, 규제는 <b>시행일</b>부터 적용됩니다 — '
        f'시행 전후로 상품 메시지가 달라져야 하므로 시행일을 함께 봅니다.</div>',
        unsafe_allow_html=True)
    laws, laws_why = load_laws()
    if laws:
        _today = TODAY.isoformat()
        rows = ""
        for l in laws:
            시행 = l.get("시행일") or "—"
            future = 시행 > _today
            badge = ('<span style="font-size:0.64rem;font-weight:800;color:#fff;background:#B5321F;'
                     'border-radius:4px;padding:2px 7px;margin-left:7px;">시행 예정</span>' if future else "")
            rows += (
                f'<a class="kw-link" href="{l["링크"]}" target="_blank">'
                f'<div class="kw-row" style="align-items:center;">'
                f'<span style="font-size:0.66rem;font-weight:700;color:#475467;background:#F2F4F7;'
                f'border-radius:4px;padding:2px 7px;margin-right:9px;white-space:nowrap;'
                f'min-width:60px;text-align:center;">{l["구분"]}</span>'
                f'<span class="kw-name" style="flex:1;font-size:0.84rem;">'
                f'{l.get("약칭") or l["법령명"]}{badge}</span>'
                f'<span style="font-size:0.72rem;color:{GRAY};white-space:nowrap;margin-left:8px;">'
                f'{l["제개정"]} · 공포 {l["공포일"]}</span>'
                f'<span style="font-size:0.78rem;font-weight:700;color:{NAVY};white-space:nowrap;'
                f'margin-left:12px;">시행 {시행}</span></div></a>')
        st.markdown(f'<div class="card" style="padding:8px 16px;">{rows}</div>', unsafe_allow_html=True)
        _future = [l for l in laws if (l.get("시행일") or "") > _today]
        if _future:
            st.info("**시행 예정 법령이 있습니다** — "
                    + " · ".join(f'{l.get("약칭") or l["법령명"]}({l["시행일"]} 시행)' for l in _future)
                    + "\n\n시행일 전후로 상품 설명·광고 문구 검토가 필요할 수 있습니다.")
        st.caption("국가법령정보센터 OpenAPI · 현행 법령 기준 (1일 캐시)")
    else:
        st.info(f"법령 정보를 불러오지 못했습니다. 사유: {laws_why or '알 수 없음'}")

    st.write("")
    st.caption(
        "ⓘ 이 탭은 **발표된 규제 동향(금융위)**과 **근거 법령의 현행 상태(국가법령정보센터)**를 함께 봅니다. "
        "다만 개별 조문이 우리 상품에 갖는 의미와 컴플라이언스 판단은 담당 부서 확인이 필요합니다.")

st.write("")
st.caption(
    "ⓘ 시장 데이터는 **한국거래소 통계정보**를 사용한 결과입니다 "
    "(KRX Data Marketplace OPEN API — 지수·ETF 일별시세). "
    "투자자별 순매수는 한국투자증권 KIS Open API. "
    "검색량(네이버 데이터랩), 뉴스(구글)·규제(금융위), "
    "채널 콘텐츠(공식 홈페이지·유튜브·블로그 RSS)도 모두 실데이터입니다. "
    "주간 배치: weekly_batch.py · etf_batch.py · channel_batch.py"
)
