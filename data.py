"""데모 데이터 생성 및 실시간 지수 수집 모듈.

실제 운영 시 KRX / 구글뉴스 / 유튜브 API 연동부로 교체하는 것을 전제로,
동일한 스키마의 데모 데이터를 제공한다.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

RNG = np.random.default_rng(42)

# ──────────────────────────────────────────────
# ETF 유니버스 (종목명, 테마, 운용사)
# ──────────────────────────────────────────────
ETF_UNIVERSE = [
    ("KODEX 미국반도체", "반도체", "KODEX"),
    ("TIGER 미국반도체나스닥", "반도체", "TIGER"),
    ("KODEX AI전력핵심설비", "AI·전력", "KODEX"),
    ("TIGER AI코리아그로스액티브", "AI·전력", "TIGER"),
    ("KODEX 2차전지산업", "2차전지", "KODEX"),
    ("TIGER 2차전지테마", "2차전지", "TIGER"),
    ("KODEX K-방산", "방산", "KODEX"),
    ("PLUS K방산", "방산", "PLUS"),
    ("KODEX 미국나스닥100", "미국빅테크", "KODEX"),
    ("TIGER 미국나스닥100", "미국빅테크", "TIGER"),
    ("ACE 미국빅테크TOP7", "미국빅테크", "ACE"),
    ("KODEX 200", "국내대표지수", "KODEX"),
    ("RISE 200", "국내대표지수", "RISE"),
    ("KODEX 골드선물(H)", "금·원자재", "KODEX"),
    ("ACE KRX금현물", "금·원자재", "ACE"),
    ("KODEX 미국30년국채액티브", "채권·금리", "KODEX"),
    ("TIGER 미국30년국채", "채권·금리", "TIGER"),
    ("KODEX 바이오", "바이오", "KODEX"),
    ("TIGER 바이오TOP10", "바이오", "TIGER"),
    ("KODEX 고배당", "배당", "KODEX"),
    ("RISE 고배당", "배당", "RISE"),
    ("KODEX 은행", "금융", "KODEX"),
    ("TIGER 은행고배당플러스", "금융", "TIGER"),
    ("KODEX 원자력", "원자력", "KODEX"),
    ("HANARO 원자력iSelect", "원자력", "HANARO"),
    ("KODEX CD금리액티브", "단기자금", "KODEX"),
    ("TIGER CD금리투자KIS", "단기자금", "TIGER"),
    ("KODEX 미국S&P500", "미국빅테크", "KODEX"),
    ("ACE 미국S&P500", "미국빅테크", "ACE"),
    ("RISE 미국AI밸류체인", "AI·전력", "RISE"),
    ("SOL 미국배당다우존스", "배당", "SOL"),
    ("SOL 조선TOP3플러스", "조선", "SOL"),
    ("SOL 미국AI소프트웨어", "AI·전력", "SOL"),
    ("KODEX K-친환경조선해운액티브", "조선", "KODEX"),
    ("HANARO Fn K-반도체", "반도체", "HANARO"),
    ("HANARO 200", "국내대표지수", "HANARO"),
    ("PLUS 고배당주", "배당", "PLUS"),
    ("PLUS 태양광&ESS", "AI·전력", "PLUS"),
    ("RISE 방위산업", "방산", "RISE"),
    ("TIME 글로벌AI인공지능액티브", "AI·전력", "TIME"),
    ("TIME K바이오액티브", "바이오", "TIME"),
    ("TIME 미국나스닥100액티브", "미국빅테크", "TIME"),
]

# 모니터링 대상 — 국내 ETF 순자산 점유율 상위 10개 브랜드, 점유율 순
# (KRX 2026-12-09: 합계 98.1%. KODEX 39.2 · TIGER 31.3 · RISE 7.9 · ACE 7.4 · SOL 4.6 ·
#  PLUS 2.6 · TIME 1.6 · KIWOOM 1.3 · HANARO 1.2 · 1Q 1.0). 8개로 두면 8위 KIWOOM이
# 빠지고 9위 HANARO가 들어가 '상위 N개'라는 정의가 성립하지 않았다.
ISSUERS = ["KODEX", "TIGER", "RISE", "ACE", "SOL", "PLUS", "TIME", "KIWOOM", "HANARO", "1Q"]

THEMES = sorted({t for _, t, _ in ETF_UNIVERSE})

# ══════════════════════════════════════════════
# ETF 실데이터 (scripts/etf_batch.py 산출) — 있으면 데모 유니버스를 대체한다
# 매수강도 = 주간 순유입(Δ상장좌수 × NAV) ÷ 순자산.
# 예전엔 개인 순매수를 썼지만 그것은 장내 손바뀜이라 ETF 규모 변화를 뜻하지 않고,
# KRX Open API가 투자자별 순매수를 제공하지 않아 설정·환매 기준으로 바꿨다.
# (아래 옛 주석은 개인 순매수를 골랐던 이유 — 기록으로 남긴다)
# 예전 기준: 개인 순매수 ÷ 순자산. ETF의 금융투자는 LP 설정·환매가 지배해
# 마케팅 반응 지표로 부적절하므로 개인 기준을 쓴다 (실측 근거는 etf_batch.py 참조).
# ══════════════════════════════════════════════
_ETF_FLOWS_PATH = Path(__file__).parent / "data" / "etf_flows.json"


def load_etf_flows() -> dict | None:
    """배치 산출물 로드. 없으면 None(→ 데모 유지)."""
    try:
        if _ETF_FLOWS_PATH.exists():
            d = json.loads(_ETF_FLOWS_PATH.read_text())
            return d if d.get("etfs") else None
    except Exception:
        pass
    return None


# ── 과거 주차 보기 — 분석 주차를 과거로 고르면 모든 탭이 그 주 기준으로 계산한다 ──
def week_friday(label: str, latest: str) -> dt.date | None:
    """주차 라벨('12월 3주') → 그 주 금요일. latest(ISO) 이전 80주 안에서 찾는다."""
    try:
        d = dt.date.fromisoformat(latest[:10])
    except Exception:
        return None
    fri = d - dt.timedelta(days=(d.weekday() - 4) % 7)
    for _ in range(80):
        if week_label_of(fri.isoformat()) == label:
            return fri
        fri -= dt.timedelta(weeks=1)
    return None


def flows_upto(flows: dict, label: str) -> dict:
    """etf_flows를 그 주까지로 자른다 — 그 뒤에 상장한 종목은 빼고, 순자산은 그 주 값.

    주별 순자산(주간[].순자산억)이 없는 옛 산출물은 종목 단위 최신 순자산을 그대로 둔다.
    거래대금20일억은 최신 값만 저장돼 있어 그대로 남는다."""
    weeks = flows.get("weeks", [])
    if label not in weeks:
        return flows
    keep = set(weeks[: weeks.index(label) + 1])
    out = {**flows, "weeks": [w for w in weeks if w in keep]}
    for key in ("etfs", "계열etfs"):
        rows = []
        for e in flows.get(key, []):
            fw = e.get("첫주차")
            if fw and fw not in keep:          # 그 주에는 아직 상장 전
                continue
            wk = [w for w in e.get("주간", []) if w.get("주차") in keep]
            if e.get("주간") and not wk and not fw:
                continue
            aum = next((w["순자산억"] for w in reversed(wk) if w.get("순자산억")), None)
            rows.append({**e, "주간": wk, "순자산억": aum if aum is not None else e.get("순자산억"),
                         "신규상장": not wk})
        out[key] = rows
    return out


def _gnews_window(q: str, end: dt.date | None, days: int) -> str:
    """구글 뉴스 검색어에 기간을 붙인다 — 과거 주차면 그 주까지 days일, 아니면 그대로."""
    if end is None:
        return q
    q = re.sub(r"\s*when:\d+d", "", q)
    return f"{q} after:{(end - dt.timedelta(days=days)).isoformat()} before:{(end + dt.timedelta(days=1)).isoformat()}"


# ── ETF 분류 (테마·기초시장·브랜드) — 배치와 리포트가 공유하는 단일 기준 ──────
ETF_BRANDS = ["KODEX", "TIGER", "RISE", "ACE", "SOL", "PLUS", "TIME", "KIWOOM", "HANARO", "1Q"]
# 옛 브랜드명 → 현재 브랜드. 과거 스냅샷·캐시에 옛 이름으로 남은 상품을 같은 브랜드로 센다.
#   TIMEFOLIO → TIME (2026 리브랜딩) · KOSEF·히어로즈 → KIWOOM (키움투자자산운용 통합)
_BRAND_ALIAS = {"TIMEFOLIO": "TIME", "KOSEF": "KIWOOM", "히어로즈": "KIWOOM"}
ETF_MARKETS = [
    ("미국", r"미국|나스닥|S&P|필라델피아|다우|러셀|테슬라|엔비디아|팔란티어|애플|마이크로소프트|아마존|알파벳|메타|넷플릭스|브로드컴|일라이릴리|버크셔|코인베이스|AMD"),
    ("중국", r"차이나|중국|항셍|홍콩"),
    ("일본", r"일본|닛케이"),
    ("인도", r"인도|니프티"),
    ("글로벌", r"글로벌|선진국|신흥국|월드|해외"),
]
ETF_THEMES = [
    ("반도체", r"반도체|SEMI|메모리|파운드리"),
    ("AI·전력", r"AI|인공지능|전력|광통신|데이터센터"),
    ("2차전지", r"2차전지|배터리|전고체|리튬"),
    ("방산", r"방산|우주항공|K-?방산"),
    ("조선", r"조선|해운"),
    ("원자력", r"원자력|SMR|원전"),
    ("바이오", r"바이오|헬스케어|제약"),
    ("커버드콜", r"커버드콜"),
    ("배당", r"배당|고배당|리츠"),
    ("채권", r"채권|국채|금리|CD|단기자금|통안"),
    ("금·원자재", r"금현물|골드|은|원유|구리|원자재"),
    ("빅테크", r"빅테크|테크|나스닥100|매그니피센트|M7"),
    ("로봇·모빌리티", r"로봇|로보틱스|휴머노이드|자율주행|모빌리티|드론|UAM|전기차|테슬라"),
    ("신재생·수소", r"수소|신재생|클린에너지|태양광|풍력|탄소|기후|천연가스"),
    ("환율·통화", r"달러선물|엔선물|환헤지|머니마켓|SOFR"),
    ("연금·자산배분", r"TDF\d|TRF\d|멀티에셋|자산배분|퇴직연금"),
    ("팩터·스타일", r"가치주|성장주|우량주|모멘텀|퀄리티|밸류Plus|최소변동성|멀티팩터|동일가중"),
    ("국가지수", r"인도|차이나|중국본토|일본|유럽|대만|베트남|Nifty|CSI|TOPIX|니케이|HSCEI|ChiNext"),
    ("국내섹터", r"건설|철강|증권|보험|자동차|운송|기계장비|경기소비재|필수소비재|게임|K콘텐츠|웹툰"),
    ("시장대표", r"200|코스피|코스닥|S&P500|MSCI|KRX300|KTOP30|밸류업|Top10|Top5"),
]


def classify_etf(name: str) -> tuple[str, str]:
    market = next((m for m, pat in ETF_MARKETS if re.search(pat, name, re.I)), "한국")
    theme = next((t for t, pat in ETF_THEMES if re.search(pat, name, re.I)), "기타")
    return theme, market


# ── KRX 공식 ETF 분류 — 정보데이터시스템 'ETF 전종목 기본정보' ─────────────
# 위 키워드 분류(ETF_THEMES·ETF_MARKETS)는 직접 정한 규칙이라 보는 사람이 확인할 수
# 없고 틀리기도 한다(실측 2026-12-11: 기초시장 68개 오분류, '채권' 테마 63개가 공식으로는
# 혼합자산·기타, KODEX 은행이 '은' 때문에 '금·원자재'). 화면 문구와 판정은 공식 분류를 쓴다.
# Open API에는 이 정보가 없어(404) 사람이 CSV를 내려받아 넣는다 — 신규 상장이 쌓이면
# 다시 받는다. 파일에 없는 상품(신규 상장·상장폐지)은 None — 분류를 추측하지 않는다.
KRX_ETF_BASE_PATH = Path(__file__).parent / "data" / "krx_etf_base.csv"
_krx_base_cache: dict = {}


def krx_etf_base() -> dict[str, dict]:
    """{단축코드: 행(dict)} — 기초지수명·기초시장분류·기초자산분류·추적배수·복제방법·운용사 등."""
    if "rows" not in _krx_base_cache:
        try:
            import csv
            with KRX_ETF_BASE_PATH.open(encoding="utf-8") as f:
                _krx_base_cache["rows"] = {r["단축코드"]: r for r in csv.DictReader(f)}
        except Exception:
            _krx_base_cache["rows"] = {}
    return _krx_base_cache["rows"]


def krx_class(name: str) -> dict | None:
    """ETF 이름 → KRX 공식 분류 행. 파일에 없으면 None."""
    return krx_etf_base().get(_name_to_ticker().get(name, ""))


def index_label(idx_name: str) -> str:
    """공식 기초지수명을 문장에 쓸 이름으로 — 끝의 괄호 주석과 '지수'만 걷어낸다.
    'KEDI 코리아 휴머노이드로봇산업 지수 (PR)' → 'KEDI 코리아 휴머노이드로봇산업'."""
    s = (idx_name or "").strip()
    while re.search(r"\s*\([^()]*\)\s*$", s):
        s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    return re.sub(r"\s*지수$", "", s).strip()


# 삼성 계열 브랜드 — 모니터링 대상(ISSUERS)이 아니라 '우리 라인업'으로 본다.
# 삼성액티브자산운용(2022년 삼성자산운용에서 분할)은 액티브 ETF를 KoAct로 낸다.
# 출시 후보를 고를 때 KoAct가 이미 가진 상품과 비슷한 것은 피한다 — 실제로 두 회사는
# KoAct 주력(코스닥·바이오헬스케어·밸류업·배당성장 액티브)을 KODEX로 내지 않았다.
AFFILIATE_BRANDS = {"KoAct": "삼성액티브자산운용"}


def affiliate_of(name: str) -> str | None:
    return next((b for b in AFFILIATE_BRANDS if name.startswith(b + " ")), None)


def etf_brand_of(name: str) -> str | None:
    for old, new in _BRAND_ALIAS.items():          # 'TIMEFOLIO'가 'TIME'보다 먼저 걸려야 한다
        if name.startswith(old):
            return new
    for b in ETF_BRANDS:
        if name.startswith(b + " ") or name == b or (b != "1Q" and name.startswith(b)):
            return b
    return None


def etf_product_type(name: str) -> str:
    """ETF명으로 상품 유형 추론 — 공백 영역의 경쟁 구도 분석용."""
    if re.search(r"커버드콜", name):
        return "커버드콜"
    if re.search(r"액티브", name):
        return "액티브"
    if re.search(r"TOP\s?\d+", name):
        return "집중(TOP)"
    return "지수추종"


def _intensity_at(netbuy_df, name: str, week: str):
    """특정 ETF의 해당 주 개인 매수강도. 없으면 None."""
    if netbuy_df is None or not len(netbuy_df):
        return None
    r = netbuy_df[(netbuy_df["종목명"] == name) & (netbuy_df["주차"] == week)]
    if len(r) and pd.notna(r.iloc[0].get("매수강도")):
        return float(r.iloc[0]["매수강도"])
    return None


_NEWLISTING_INTENSITY = 40.0   # 이 이상은 신규상장 첫 주 유입 왜곡으로 본다


# ETF명은 숫자·영문으로 끝나는 경우가 많다(TOP10, S&P500, 2X, Plus). 한글이 아니라고
# 받침 없음으로 처리하면 'TOP10를'처럼 틀린 조사가 나가므로 읽는 소리의 받침을 쓴다.
# 숫자는 끝자리 읽기 기준 — 영·일·삼·육·칠·팔은 받침, 이·사·오·구는 없음.
_DIGIT_JONG = {"0": 8, "1": 8, "2": 0, "3": 16, "4": 0,
               "5": 0, "6": 1, "7": 8, "8": 8, "9": 0}
# 영문은 알파벳 이름의 받침 (L 엘 · M 엠 · N 엔 · R 아르 · X 엑스는 없음)
_ALPHA_JONG = {"l": 8, "m": 16, "n": 4, "r": 8}


def _has_jong(word: str) -> int | None:
    """마지막 글자의 받침 코드(0=없음). 판별 불가면 None."""
    if not word:
        return None
    ch = (word.rstrip(")]》」 ") or word)[-1]
    c = ord(ch)
    if 0xAC00 <= c <= 0xD7A3:
        return (c - 0xAC00) % 28
    if ch.isdigit():
        return _DIGIT_JONG[ch]
    if ch.isascii() and ch.isalpha():
        return _ALPHA_JONG.get(ch.lower(), 0)
    return None


def _eun(w: str) -> str:      # 은/는
    j = _has_jong(w)
    return f"{w}은" if j else f"{w}는"


def _euro(w: str) -> str:    # 으로/로 (ㄹ받침은 '로')
    j = _has_jong(w)
    return f"{w}로" if j in (None, 0, 8) else f"{w}으로"


def _ga(w: str) -> str:      # 이/가
    j = _has_jong(w)
    return f"{w}이" if j else f"{w}가"


def _reul(w: str) -> str:    # 을/를
    j = _has_jong(w)
    return f"{w}을" if j else f"{w}를"


# 키워드 테마 → 섹터. 지금은 신규 ETF 출시 후보(launch_niche_review)가 쓴다 — 아래
# product_sector(공식 분류·구성종목)로 바꿀 예정.
# 테마×시장 → 시그널 보드 섹터. 이름이 아니라 '실제로 담는 종목이 같은가'로 잇는다.
#
# 시장을 빼고 테마 이름만으로 찾으면 해외 상품이 국내 섹터 국면으로 판정된다.
# 실측(2026-10): 'AI·전력·글로벌'이 국내 AI·전력의 '태동기'로 잡혀 출시 후보 1순위에
# 올랐는데, 실제로 봐야 할 미국AI전력은 '쇠퇴기'였다. KODEX 미국반도체도 국내
# 반도체 국면으로 판정되고 있었다.
#
# 구성종목이 다른 조합은 일부러 비워둔다 — 틀린 국면은 '미상'보다 나쁘다.
#   방산·글로벌(록히드·RTX)  ≠ 미국우주항공(로켓랩·AST 소형 우주주)
#   빅테크·글로벌(경쟁 상품이 게임테크 1종) ≠ 미국AI테크(엔비디아·MS 대형주)
#   원자력·글로벌(카메코·우라늄)  ≠ 미국AI전력(GE버노바·버티브 전력 인프라)
_SECTOR_MAP = {
    # 국내 — 같은 이름의 KRX 섹터·KODEX 테마
    ("반도체", "한국"): "반도체", ("AI·전력", "한국"): "AI·전력",
    ("2차전지", "한국"): "2차전지", ("방산", "한국"): "방산",
    ("조선", "한국"): "조선", ("원자력", "한국"): "원자력",
    ("바이오", "한국"): "헬스케어",        # KRX 헬스케어 = 삼성바이오·셀트리온·알테오젠
    ("빅테크", "한국"): "정보기술",        # 코리아테크 계열 = 삼성전자·SK하이닉스 중심
    # 해외 — 시그널 보드의 해외 섹터는 미국 상장 종목으로 구성된다.
    # 글로벌 반도체·AI전력 상품도 구성 대부분이 미국 종목이라 같은 섹터로 본다.
    ("반도체", "미국"): "미국반도체", ("반도체", "글로벌"): "미국반도체",
    ("AI·전력", "미국"): "미국AI전력", ("AI·전력", "글로벌"): "미국AI전력",
}


def sector_for(theme: str, market: str) -> str | None:
    """테마×시장의 국면을 읽을 시그널 보드 섹터. 근거가 없으면 None(국면 미상)."""
    return _SECTOR_MAP.get((theme, market))


# ── 상품 → 섹터 배정 — 상품의 국면을 어느 섹터로 읽을지 ─────────────────────────
# (지금은 호출처가 없다 — '현재 마케팅 점검'용으로 만들었고 그 섹션은 뺐다. 신규 ETF 출시
#  후보의 키워드 섹터 배정(sector_for)을 이것으로 바꿀 예정.)
# 예전엔 상품명 키워드 테마로 정했다(_SECTOR_MAP). 테마가 섹터에 안 이어지면 국면을 안 보고
# '지속(전략상품)'이 됐다 — KODEX 은행('은'→금·원자재)·증권·건설·자동차가 그랬고, 이들은
# 바로 ④-B가 확산기 후보로 추천하는 섹터였다. 'AI' 키워드 하나로 미국AI소프트웨어·에이전트
# 상품이 미국AI전력에 붙기도 했다(실측 2026-12-11). 이제 공식 분류와 구성종목으로 정한다:
#   0) KRX 공식 기초자산분류가 주식이 아니거나 인버스면 섹터 국면 대상이 아니다
#   1) 기초지수가 그 섹터의 가격 기준(KRX 섹터지수, 또는 기준 ETF의 기초지수)과 같다
#   2) 국내 — 보유 비중의 SECTOR_COV_MIN 이상이 한 섹터 구성종목이고 2위보다 MARGIN 이상 높다,
#            또는 그 섹터 대표 KODEX 상품과 구성종목이 OVERLAP_MIN 이상 겹친다(DiD 대조군과 같은 선)
#      해외 — 섹터 기준 ETF와 수익률 상관 CORR_MIN 이상 + 변동 폭 VOL_BAND(DiD와 같은 기준)
# 80%를 쓰는 이유: 시장지수 상품도 삼성전자·SK하이닉스 때문에 정보기술 섹터 비중이 72%까지
# 나온다(KODEX 200·KRX300). 그보다 높아야 섹터 상품이다.
SECTOR_COV_MIN = 80.0
SECTOR_COV_MARGIN = 10.0
# 지주회사 → 사업회사로 간주. SK스퀘어는 SK하이닉스 지주회사이고 일별 수익률 상관 0.92
# (2026-04-21~12-11, 159거래일 — 삼성전자↔SK하이닉스 0.89보다 높다).
_LOOK_THROUGH = {"402340": "000660"}
# 좁은 섹터 우선 — KRX 정보기술에도 삼성전자·SK하이닉스가 들어 있어, 반도체 상품의 정보기술
# 비중이 반도체 비중 이상으로 나온다. 반도체 비중이 기준을 넘으면 더 구체적인 반도체로 본다.
_SECTOR_PARENT = {"반도체": "정보기술"}
_UNIVERSE_PATH = Path(__file__).parent / "data" / "sector_universe.json"


def _sector_rosters() -> dict[str, set]:
    """{섹터: 구성종목 티커 집합} — sector_universe.json(국내 섹터만 명부가 있다)."""
    if "ros" not in _krx_base_cache:
        try:
            u = json.loads(_UNIVERSE_PATH.read_text())
            _krx_base_cache["ros"] = {x["섹터"]: {m.get("티커") for m in x.get("종목", []) if m.get("티커")}
                                      for x in u.get("sectors", [])}
        except Exception:
            _krx_base_cache["ros"] = {}
    return _krx_base_cache["ros"]


def product_sector(name: str, board: list) -> tuple[str | None, str]:
    """상품의 국면을 읽을 시그널 보드 섹터와 그 근거. 섹터 상품이 아니면 (None, 이유)."""
    k = krx_class(name)
    if not k:
        return None, "KRX 공식 분류에 없는 상품"
    idx = index_label(k.get("기초지수명", ""))
    if k.get("기초자산분류") != "주식":
        return None, f"{k.get('기초자산분류')} 상품 · 기초지수 {idx}"
    if "인버스" in (k.get("추적배수") or ""):
        return None, f"인버스 상품 · 기초지수 {idx}"
    code2name = {v: n for n, v in _name_to_ticker().items()}
    refs = {}      # 섹터 → (기준 지수명, 기준 ETF 이름, 대표 KODEX, 해외 여부)
    for r in board:
        pr = r.get("가격기준") or {}
        if pr.get("종류") == "index":
            ix, etf = pr.get("코드"), None
        elif pr.get("종류") == "etf":
            ix, etf = (krx_etf_base().get(pr.get("코드")) or {}).get("기초지수명"), code2name.get(pr.get("코드"))
        else:
            ix, etf = None, None
        refs[r["섹터"]] = (ix, etf, r.get("KODEX") or None, r.get("군") == "해외")
    tix = _idx_key(k.get("기초지수명"))
    for s, (ix, _e, _k, _a) in refs.items():
        if ix and _idx_key(ix) == tix:
            return s, f"기초지수가 {s} 섹터 기준과 같음 ({index_label(ix)})"
    market = k.get("기초시장분류")
    if market == "국내":
        h = _holdings().get(_name_to_ticker().get(name, ""))
        ros = _sector_rosters()
        cov: dict[str, float] = {}
        tot = sum(h.values()) if h else 0
        if tot:
            for s, (_i, _e, _k, abroad) in refs.items():
                if not abroad and ros.get(s):
                    cov[s] = 100 * sum(w for c, w in h.items() if _LOOK_THROUGH.get(c, c) in ros[s]) / tot
        for child, parent in _SECTOR_PARENT.items():
            c = cov.get(child, 0)
            if c >= SECTOR_COV_MIN and cov.get(parent, 0) >= c:
                rest = max((v for s, v in cov.items() if s not in (child, parent)), default=0)
                if c - rest >= SECTOR_COV_MARGIN:
                    return child, f"보유 비중의 {c:.0f}%가 {child} 섹터 종목"
        ranked = sorted(cov.items(), key=lambda x: -x[1])
        if ranked and ranked[0][1] >= SECTOR_COV_MIN and (
                len(ranked) < 2 or ranked[0][1] - ranked[1][1] >= SECTOR_COV_MARGIN):
            return ranked[0][0], f"보유 비중의 {ranked[0][1]:.0f}%가 {ranked[0][0]} 섹터 종목"
        ovs = sorted(((holdings_overlap(name, kp) or 0, s, kp) for s, (_i, _e, kp, abroad) in refs.items()
                      if kp and kp != name and not abroad), reverse=True)
        if ovs and ovs[0][0] >= OVERLAP_MIN:
            return ovs[0][1], f"{ovs[0][2]}와 구성종목 {ovs[0][0]:.0f}% 겹침"
    elif market == "해외":
        best = []
        for s, (_i, etf, _k, abroad) in refs.items():
            if not abroad or not etf or etf == name:
                continue
            c, _n = return_corr(name, etf)
            v = vol_ratio(name, etf)
            if c is not None and c >= CORR_MIN and v and VOL_BAND[0] <= v <= VOL_BAND[1]:
                best.append((c, s, etf, v))
        if best:
            c, s, etf, v = max(best)
            return s, f"{etf}와 수익률 상관 {c:.2f} · 변동 폭 {v:.2f}배"
    return None, f"기초지수 {idx}" + (" (국내&해외)" if market == "국내&해외" else "")


def marketed_kodex(events: list) -> list[str]:
    """지금 집행 중인 KODEX 마케팅 상품(표기명) — 리워드를 건 '이벤트'만 센다.

    블로그 소개 글까지 넣으면 예산이 나가지 않는 상품도 '집행 중'이 된다.
    확산기 후보의 '집행 중' 표시와 규제 교차 경고가 쓴다.
    (예전엔 여기서 국면으로 확대·축소를 판정하는 '현재 마케팅 점검'을 냈다 — 에이전트의 목적은
    확산기 섹터에 선제 마케팅을 제안하는 것이라 2026-12-11 뺐다.)"""
    out = []
    for e in events:
        name = e.get("표기명", "")
        if e.get("유형") == EVENT and name and name not in out:
            out.append(name)
    return out


def build_recommendations(board: list, netbuy_df, week: str,
                          search_deltas: dict | None = None,
                          campaigns: list | None = None) -> list[dict]:
    """국면 × 자금 × 검색 × 재매집 × 캠페인을 교차해 다음 주 마케팅 권고를 생성.

    각 권고: {우선순위, rank, 분류, 제목, 근거}. rank가 낮을수록 상단(적극>선점>유지>관찰>주의).
    규칙:
      - 확산기 섹터 + 보유 KODEX 상품 → 적극 마케팅 (자금 유입 동반 시 근거 강화)
      - 현재 집행 중 캠페인 + 순유입 반응 → 유지 (신규상장 왜곡은 분리 표기)
      - 태동기 섹터 → 선점 콘텐츠
      - 쇠퇴기 + 외국인·연기금 재매집(+) → 출시 준비 관찰
      - 검색 급등하나 과열·쇠퇴 국면 → 신규 대량 출시 주의
    """
    recs = []
    search_deltas = search_deltas or {}

    # 1) 확산기 적극 마케팅
    for r in board:
        if r.get("단계") != "확산기":
            continue
        prod = r.get("KODEX", "")
        wr = r.get("주간수익률")
        inten = _intensity_at(netbuy_df, prod, week)
        why = f"{_eun(r['섹터'])} 확산 국면(상대강도 {r.get('RS수준')}) — 관심이 오르는 구간이라 보유 상품 마케팅 집중이 정석입니다."
        if inten is not None and 0 < inten < _NEWLISTING_INTENSITY:
            why += f" 순유입 강도 {inten:+.2f}%로 자금이 이미 유입 중이라 증폭 효과가 큽니다."
        if wr is not None and wr < -3:
            why += f" 단, 이번 주 {wr:+.1f}% 조정 중이라 방어 메시지 병행이 안전합니다."
        recs.append({"우선순위": "적극", "rank": 0, "분류": "확산기",
                     "제목": f"{r['섹터']} — {prod or 'KODEX 보유 상품'} 광고 집중", "근거": why})

    # 2) 집행 중 캠페인 유지 (자금 반응 확인)
    seen = set()
    for e in (campaigns or []):
        etf = e.get("ETF", "")
        if etf in seen:
            continue
        seen.add(etf)
        inten = _intensity_at(netbuy_df, etf, week)
        if inten is not None and inten >= _NEWLISTING_INTENSITY:
            why = f"신규상장 첫 주 유입(개인 강도 {inten:+.0f}%는 상장 효과 포함). 초기 모멘텀을 확산기 진입까지 이어가는 집행 유지가 필요합니다."
        elif inten is not None and inten > 0:
            why = f"현재 3채널 집행 중이며 순유입 강도 {inten:+.2f}%로 실제 자금 반응이 확인됩니다 — 감이 아닌 데이터 근거로 유지 가치가 있습니다."
        else:
            why = "현재 집행 중인 캠페인. 다음 주 순유입 반응을 보고 지속 여부를 판단합니다."
        recs.append({"우선순위": "유지", "rank": 2, "분류": "캠페인",
                     "제목": f"{e.get('표기명', etf)} 캠페인 유지", "근거": why})

    # 3) 태동기 선점
    for r in board:
        if r.get("단계") != "태동기":
            continue
        prod = r.get("KODEX", "")
        recs.append({"우선순위": "선점", "rank": 1, "분류": "태동기",
                     "제목": f"{r['섹터']} 선점 콘텐츠 검토",
                     "근거": f"{_eun(r['섹터'])} 유일한 태동 국면. {_euro(prod or 'KODEX 보유 상품')} 확산 전환 전 인지도를 미리 확보하는 것이 태동기 액션입니다."})

    # 4) 쇠퇴기 재매집 → 출시 준비 관찰
    decl = []
    for r in board:
        if r.get("단계") == "쇠퇴기":
            smart = (r.get("외국인13주억") or 0) + (r.get("연기금13주억") or 0)
            if smart > 0:
                decl.append((r["섹터"], smart, r.get("KODEX", "")))
    decl.sort(key=lambda x: -x[1])
    if decl:
        names = " · ".join(f"{s}(+{sm:,}억)" for s, sm, _ in decl[:2])
        recs.append({"우선순위": "관찰", "rank": 3, "분류": "재매집",
                     "제목": "쇠퇴기 재매집 섹터 출시 준비 모니터링",
                     "근거": f"{names} 등은 가격은 쇠퇴기지만 외국인·연기금이 순매수 전환 중 — 출시 리드타임(수개월)을 벌기 위한 파이프라인 후보입니다. 순환/구조 성격은 담당자 판단이 필요합니다."})

    # 5) 검색 급등 × 국면 부적기 → 주의
    stage_map = {r["섹터"]: r.get("단계", "") for r in board}
    _theme_sector = {"조선": "조선", "AI반도체": "반도체", "반도체": "반도체",
                     "2차전지": "2차전지", "방산": "방산", "원자력": "원자력", "K-방산": "방산"}
    hot = []
    for kw, v in sorted(search_deltas.items(), key=lambda x: -x[1])[:4]:
        if v < 15:
            continue
        sec = _theme_sector.get(kw)
        stg = stage_map.get(sec, "") if sec else ""
        if stg in ("과열기", "쇠퇴기"):
            hot.append(f"{kw}(검색 +{v:.0f}%·{stg})")
    if hot:
        recs.append({"우선순위": "주의", "rank": 4, "분류": "국면불일치",
                     "제목": "검색 급등 테마 — 신규 대량 출시 주의",
                     "근거": f"{' · '.join(hot)}. 관심은 최고조이나 국면상 고점/쇠퇴 구간이라, 신규 대량 출시보다 기존 상품 방어적 마케팅이 적합합니다."})

    recs.sort(key=lambda x: x["rank"])
    return recs


def real_netbuy_frame(flows: dict) -> pd.DataFrame:
    """배치 산출물 → 자금 유입 분석용 데이터프레임.
    컬럼: 주차·종목명·테마·기초시장·운용사·순매수액(주간 순유입, 억)·순자산(억)

    '순매수액' 열 이름은 그대로 두되 내용은 순유입(Δ상장좌수 × NAV)이다.
    개인 순매수는 장내 손바뀜이라 ETF 규모 변화를 뜻하지 않는 데다, KRX
    Open API가 투자자별 순매수를 제공하지 않아 좌수 기반으로 바꿨다.
    옛 산출물도 읽을 수 있게 개인순매수억을 대체 키로 남긴다."""
    rows = []
    for e in flows.get("etfs", []):
        aum = e.get("순자산억")
        # 테마·기초시장은 JSON에 저장된 값 대신 현재 규칙으로 다시 분류한다.
        # 배치를 다시 돌리지 않아도 분류 개선이 즉시 반영되고, 규칙이 한 곳에만 있다.
        theme, market = classify_etf(e["종목명"])
        if not e.get("주간"):
            # 상장 직후라 주간 이력이 없다. 유니버스(라인업·이름 매칭·순자산)에는
            # 있어야 하므로 값 없는 한 줄을 남긴다 — 순매수액은 NaN이라 DiD·강도
            # 계산에서 자동으로 빠진다.
            rows.append({
                "주차": None, "종목명": e["종목명"], "테마": theme,
                "기초시장": market, "운용사": e["운용사"],
                "기초지수": e.get("기초지수", ""), "첫주차": e.get("첫주차"),
                "순매수액": float("nan"), "순자산": aum,
                "개인순매수": None, "외국인순매수": None, "기관순매수": None,
            })
            continue
        for w in e.get("주간", []):
            flow = w.get("순유입억")
            if flow is None:
                flow = w.get("개인순매수억", 0)
            rows.append({
                "주차": w["주차"], "종목명": e["종목명"], "테마": theme,
                "기초시장": market, "운용사": e["운용사"],
                "기초지수": e.get("기초지수", ""), "첫주차": e.get("첫주차"),
                "순매수액": flow, "순자산": aum,
                # 그 주 순자산 — 유입강도의 분모(전주 순자산)를 주마다 다르게 잡는다.
                # '순자산'은 최신 값 하나라 대조군 가중치·규모 판정용으로 남긴다.
                "주순자산": w.get("순자산억"),
                # 장내 매매 주체 — 순유입(설정·환매)과 다른 면을 본다.
                # 순유입: '새 돈이 들어왔나' / 개인 순매수: '개인이 샀나'.
                "개인순매수": w.get("개인순매수억"),
                "외국인순매수": w.get("외국인순매수억"),
                "기관순매수": w.get("기관순매수억"),
            })
    df = pd.DataFrame(rows)
    if len(df):
        order = {w: i for i, w in enumerate(flows.get("weeks", []))}
        df["_o"] = df["주차"].map(order)
        df = df.sort_values(["종목명", "_o"]).drop(columns="_o").reset_index(drop=True)
    return df


def week_labels(n: int = 8) -> list[str]:
    """최근 n주의 주차 라벨 (예: '6월 4주')."""
    today = dt.date.today()
    labels = []
    for i in range(n - 1, -1, -1):
        d = today - dt.timedelta(weeks=i)
        week_no = (d.day - 1) // 7 + 1
        labels.append(f"{d.month}월 {week_no}주")
    return labels


def demo_netbuy_data(n_weeks: int = 8) -> pd.DataFrame:
    """주차별 순매수액·순자산 데모 데이터 (단위: 억원)."""
    weeks = week_labels(n_weeks)
    rows = []
    for name, theme, issuer in ETF_UNIVERSE:
        base_aum = float(RNG.uniform(2_000, 60_000))
        # 테마별로 수급 사이클을 달리해 자연스러운 패턴 생성
        cycle = RNG.uniform(0, np.pi)
        for w_idx, week in enumerate(weeks):
            trend = np.sin(cycle + w_idx * 0.9) * 0.8 + RNG.normal(0, 0.6)
            netbuy = base_aum * trend * 0.01  # 순자산의 ±1~2% 수준
            rows.append(
                {
                    "주차": week,
                    "종목명": name,
                    "테마": theme,
                    "운용사": issuer,
                    "순매수액": round(netbuy, 1),
                    "순자산": round(base_aum, 1),
                }
            )
            base_aum = max(base_aum + netbuy + base_aum * RNG.normal(0.001, 0.004), 500)
    return pd.DataFrame(rows)


def _prev_aum(df: pd.DataFrame) -> pd.Series:
    """종목별 전주 순자산. 주별 순자산(주순자산)이 있으면 그것을, 없으면(옛 산출물·
    업로드 엑셀) 종목 단위 순자산을 쓴다.

    예전엔 항상 종목 단위 최신 순자산이라 '전주 순자산'이 실제로는 매주 같은 최신 값이었다
    (실측 2026-12-29: KODEX 200 7월 3주 분모가 그 주 24.6조가 아니라 12월 값)."""
    base = df["순자산"]
    if "주순자산" in df.columns:
        base = df["주순자산"].where(df["주순자산"].notna(), df["순자산"])
    return base.groupby(df["종목명"]).shift(1)


def add_intensity(df: pd.DataFrame) -> pd.DataFrame:
    """매수강도 = (주간 순매수액 / 전주 순자산) × 100."""
    df = df.copy()
    df["전주순자산"] = _prev_aum(df)
    df["매수강도"] = (df["순매수액"] / df["전주순자산"] * 100).round(2)
    return df


def demo_theme_returns(n_weeks: int = 8) -> pd.DataFrame:
    """테마별 주간 수익률(%) 데모 데이터."""
    weeks = week_labels(n_weeks)
    rows = []
    for theme in THEMES:
        cycle = RNG.uniform(0, np.pi)
        momentum = RNG.normal(0, 1.2)
        for w_idx, week in enumerate(weeks):
            ret = momentum + np.sin(cycle + w_idx * 0.7) * 2.2 + RNG.normal(0, 1.0)
            rows.append({"주차": week, "테마": theme, "수익률": round(ret, 2)})
    return pd.DataFrame(rows)


# ──────────────────────────────────────────────
# 뉴스 키워드 / 운용사 동향 / AI 인사이트 (데모)
# ──────────────────────────────────────────────
def news_url(query: str) -> str:
    """구글 뉴스 검색 링크 (수집원과 동일 소스). 실운영 시 기사 원문 URL로 대체."""
    return f"https://news.google.com/search?q={quote(query)}&hl=ko&gl=KR&ceid=KR%3Ako"


# 테마 키워드 축 — 검색량(데이터랩)과 뉴스 언급량을 같은 키로 결합한다
NEWS_KEYWORDS = [
    {"키워드": "AI반도체", "언급량": 128, "증감": 41, "방향": "라이징"},
    {"키워드": "금리 인하", "언급량": 96, "증감": 18, "방향": "라이징"},
    {"키워드": "K-방산", "언급량": 87, "증감": 25, "방향": "라이징"},
    {"키워드": "월배당", "언급량": 74, "증감": 6, "방향": "유지"},
    {"키워드": "조선", "언급량": 44, "증감": 19, "방향": "라이징"},
    {"키워드": "2차전지", "언급량": 52, "증감": -21, "방향": "하락"},
    {"키워드": "금 투자", "언급량": 48, "증감": 15, "방향": "라이징"},
    {"키워드": "커버드콜", "언급량": 41, "증감": -4, "방향": "유지"},
]
for _kw in NEWS_KEYWORDS:
    _kw["url"] = news_url(_kw["키워드"] + " ETF")

AI_INSIGHTS = [
    {
        "icon": "📈",
        "title": "AI·전력 테마 푸시 강화",
        "body": "AI 전력 인프라 키워드 언급량이 주간 +41% 급증했고 테마 수익률·순매수가 동반 상승. "
        "KODEX AI전력핵심설비를 차주 대표 푸시 상품으로 제안.",
    },
    {
        "icon": "🎯",
        "title": "방산 테마 선점 콘텐츠",
        "body": "K-방산 수출 뉴스 모멘텀 대비 KODEX K-방산의 순매수강도가 경쟁 ETF보다 낮음. "
        "테마 선명성 확보를 위한 집중 콘텐츠 제작 필요.",
    },
    {
        "icon": "⚖️",
        "title": "2차전지 마케팅 축소 검토",
        "body": "2차전지 키워드 언급량 -21%, 테마 수익률 하락 전환. DiD 분석에서도 최근 캠페인 "
        "순효과가 미미해 예산 재배분을 권고.",
    },
]

# 지수·환율 수집 대상 (라벨, 종류, 코드) — 국내 2 + 해외 4 + 환율 1
INDEX_SOURCES = [
    ("코스피", "domestic", "KOSPI"),
    ("코스닥", "domestic", "KOSDAQ"),
    ("S&P 500", "world", ".INX"),
    ("나스닥", "world", ".IXIC"),
    ("닛케이 225", "world", ".N225"),
    ("가권", "world", ".TWII"),
    ("USD/KRW", "fx", "FX_USDKRW"),
]

# 실시간 조회 실패 시 사용할 지수 폴백 값
INDEX_FALLBACK = [
    {"name": "코스피", "value": "3,183.23", "change": "+0.42%", "up": True},
    {"name": "코스닥", "value": "812.44", "change": "-0.31%", "up": False},
    {"name": "S&P 500", "value": "7,526.62", "change": "+0.58%", "up": True},
    {"name": "나스닥", "value": "24,881.15", "change": "+0.72%", "up": True},
    {"name": "닛케이 225", "value": "42,310.50", "change": "-0.18%", "up": False},
    {"name": "가권", "value": "28,455.30", "change": "+0.35%", "up": True},
    {"name": "USD/KRW", "value": "1,368.50", "change": "+0.12%", "up": True},
]


def _fetch_one_index(label: str, kind: str, code: str) -> dict:
    headers = {"User-Agent": "Mozilla/5.0"}
    if kind == "domestic":
        d = requests.get(
            f"https://m.stock.naver.com/api/index/{code}/basic", headers=headers, timeout=3
        ).json()
        price, rate = d["closePrice"], float(d["fluctuationsRatio"])
    elif kind == "world":
        d = requests.get(
            f"https://api.stock.naver.com/index/{code}/basic", headers=headers, timeout=3
        ).json()
        price, rate = d["closePrice"], float(d["fluctuationsRatio"])
    else:  # fx
        d = requests.get(
            "https://m.stock.naver.com/front-api/marketIndex/prices"
            f"?category=exchange&reutersCode={code}&page=1",
            headers=headers,
            timeout=3,
        ).json()
        item = d["result"][0]
        price, rate = item["closePrice"], float(item["fluctuationsRatio"])
    return {"name": label, "value": price, "change": f"{rate:+.2f}%", "up": rate >= 0}


def fetch_live_indices() -> list[dict]:
    """네이버 증권에서 국내·해외 지수와 달러 환율을 병렬 조회. 실패 항목은 폴백 값."""
    fallback = {f["name"]: f for f in INDEX_FALLBACK}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=len(INDEX_SOURCES)) as ex:
        futures = {ex.submit(_fetch_one_index, *src): src[0] for src in INDEX_SOURCES}
        for fut, label in futures.items():
            try:
                results[label] = fut.result()
            except Exception:
                results[label] = fallback[label]
    return [results[label] for label, _, _ in INDEX_SOURCES]


# ══════════════════════════════════════════════
# 유튜브 채널 모니터링 — RSS 기반 (API 키 불필요)
# API 키(YOUTUBE_API_KEY)가 있으면 좋아요·댓글 수까지 확장 가능
# ══════════════════════════════════════════════
YOUTUBE_CHANNELS = {
    # 삼성자산운용은 채널을 나눠 쓴다 — ETF 브랜드 채널이 주력(주 9.5건),
    # 운용사 채널은 연금·교육 위주로 뜸하다(주 0.5건). 예전에는 운용사 채널만
    # 봐서 KODEX 발행량이 8개 브랜드 중 꼴찌로 잡혔다(실측 최근 7일 0건 → 8건).
    # '강남역 8번출구'는 ETF 상품 마케팅이 아니라 투자 교육 채널이라 뺀다.
    "KODEX": ["UCohjHDdtYtoKYtiCSVFoHAw",      # KODEX ETF 공식 채널 (@kodexetf)
              "UCQSlMWKs6L5lf5pz5FTbgKQ"],     # 삼성자산운용 (@samsungfund)
    "TIGER": "UCNcMZz0cIba-4xBLZcoWrBA",
    "ACE": "UCnuyNitL5SIfBJvTJcdDNLQ",
    "SOL": "UCZ_aq57IPiAdmNYlxGZ8Pfg",
    "HANARO": "UCnK3ANYTFZnF8pkEh3_cOgg",
    # 기존 값 UCZ_xAP42...는 KB'금융그룹' 채널이라 ETF와 무관한 CSR 콘텐츠가
    # 대표 영상으로 잡혔다(실측: RISE 카드에 'KB마음가게 감자탕'). 운용사 채널
    # (@kb_am)도 ETF를 다루지만 일반 펀드 홍보가 섞여 ETF 브랜드 채널만 쓴다.
    "RISE": "UCZ9jozYXT6BXl2TchjNH8hw",        # RISE ETF (@rise_etf)
    "PLUS": "UCEznrN8oroicBCrwjSyvCDA",           # 한화자산운용 (PLUS ETF)
    "TIME": "UCs7024kj-wa_c9Z5WgXbMFQ",           # TIME 액티브 ETF (타임폴리오)
    "KIWOOM": "UCVrJs3jj4ZCFIWPJ52a1NXg",         # 키움투자자산운용 키자TV (사이트 푸터 @kiwoomam)
    "1Q": "UCOQH0D5VPAoeXsNqoJ93Ndw",             # 하나TV [하나자산운용] (사이트 푸터 @hana_asset)
}

_YT_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def _fetch_channel_videos(brand: str, channel_id: str, n: int = 3) -> list[dict]:
    """유튜브 RSS는 짧은 시간에 여러 번 부르면 500/404를 돌려준다(실측).
    한 번 실패했다고 빈 화면이 되지 않도록 간격을 두고 재시도한다."""
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    last = None
    for attempt in range(4):
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if r.status_code == 200:
            break
        last = r.status_code
        time.sleep(0.8 * (attempt + 1))
    else:
        raise RuntimeError(f"HTTP {last}")
    root = ET.fromstring(r.content)
    videos = []
    for entry in root.findall("a:entry", _YT_NS)[:n]:
        vid = entry.find("yt:videoId", _YT_NS).text
        title = entry.find("a:title", _YT_NS).text
        published = entry.find("a:published", _YT_NS).text[:10]
        stats = entry.find("media:group/media:community/media:statistics", _YT_NS)
        views = int(stats.get("views")) if stats is not None else 0
        videos.append(
            {
                "brand": brand,
                "videoId": vid,
                "title": title,
                "published": published,
                "views": views,
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return videos


# 직전에 성공한 결과 — 일시적 스로틀로 화면이 통째로 비는 것을 막는다
# 유튜브 RSS는 한 번에 여러 채널을 부르면 절반 가까이 404/500을 돌려준다. 재시도로도
# 안 풀리는 IP 단위 제한이라(실측: 5회 재시도해도 9채널 중 4개 실패), 성공한 채널만
# 파일에 남겨 다음 실행에서 재사용한다. 여러 번 돌면 모든 브랜드가 채워진다.
_YT_CACHE_PATH = Path(__file__).parent / "data" / "youtube_cache.json"
_YT_LAST_GOOD: dict[str, list[dict]] = {}


def _yt_cache_load() -> None:
    if _YT_LAST_GOOD or not _YT_CACHE_PATH.exists():
        return
    try:
        d = json.loads(_YT_CACHE_PATH.read_text())
        _YT_LAST_GOOD.update({b: v for b, v in (d.get("brands") or {}).items() if v})
    except Exception:
        pass


def _yt_cache_save() -> None:
    """배포 환경의 디스크는 재배포 때 날아간다 — 실패해도 조용히 넘어간다."""
    try:
        _YT_CACHE_PATH.write_text(json.dumps(
            {"asof": dt.date.today().isoformat(), "brands": _YT_LAST_GOOD},
            ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
YOUTUBE_STATUS: dict[str, str] = {}


def _channel_tasks() -> list[tuple[str, str]]:
    """브랜드 → 채널 ID. 값이 문자열이면 1개, 리스트면 여러 개로 편다."""
    tasks = []
    for b, v in YOUTUBE_CHANNELS.items():
        for cid in ([v] if isinstance(v, str) else v):
            tasks.append((b, cid))
    return tasks


def fetch_youtube(n_per_channel: int = 3) -> dict[str, list[dict]]:
    """모니터링 브랜드 유튜브 채널의 최신 영상 수집.

    동시 8개 요청은 유튜브 스로틀을 유발해 전 채널이 한꺼번에 비는 일이 있었다
    (실측: 15건 → 0건). 동시성을 낮추고, 실패한 채널은 직전 성공분으로 대체한다.
    실패 사유는 YOUTUBE_STATUS에 남겨 화면에서 '수집 실패'와 '영상 없음'을 구분한다."""
    out: dict[str, list[dict]] = {}
    YOUTUBE_STATUS.clear()
    _yt_cache_load()
    got: dict[str, list[dict]] = {b: [] for b in YOUTUBE_CHANNELS}
    n_ok: dict[str, int] = {b: 0 for b in YOUTUBE_CHANNELS}
    errs: dict[str, list[str]] = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        futures = {
            ex.submit(_fetch_channel_videos, b, cid, n_per_channel): (b, cid)
            for b, cid in _channel_tasks()
        }
        for fut in futures:
            brand, _ = futures[fut]
            try:
                got[brand].extend(fut.result())
                n_ok[brand] += 1
            except Exception as e:
                errs.setdefault(brand, []).append(f"{type(e).__name__}: {e}")
    for brand in YOUTUBE_CHANNELS:
        # 채널이 여러 개인 브랜드는 합쳐서 최신순으로 n건만 남긴다. 채널 수만큼
        # 늘려 두면 브랜드 발행량 비교에서 그 브랜드만 상한이 커진다.
        seen, merged = set(), []
        for v in sorted(got[brand], key=lambda x: x["published"], reverse=True):
            if v["videoId"] in seen:
                continue
            seen.add(v["videoId"])
            merged.append(v)
        if merged:
            out[brand] = merged[:n_per_channel]
            _YT_LAST_GOOD[brand] = out[brand]
        else:
            out[brand] = _YT_LAST_GOOD.get(brand, [])
        # 채널 하나가 실패해도 다른 채널이 살아 있으면 '수집 실패'가 아니다
        if errs.get(brand) and not n_ok[brand]:
            YOUTUBE_STATUS[brand] = " / ".join(errs[brand])
    _yt_cache_save()
    return out


# ══════════════════════════════════════════════
# 공식 블로그 (네이버 블로그 RSS + KODEX 워드프레스 RSS) — 키 불필요
# ID 출처: 각 사 공식 홈페이지 푸터 (2026-07 실측)
# ══════════════════════════════════════════════
BRAND_BLOGS = {
    "KODEX": "https://samsungfundblog.com/feed",          # 자체 블로그 (워드프레스)
    "TIGER": "https://blog.rss.naver.com/m_invest.xml",
    "ACE": "https://blog.rss.naver.com/aceetf.xml",
    "SOL": "https://blog.rss.naver.com/soletf.xml",
    "RISE": "https://blog.rss.naver.com/riseetf.xml",
    "PLUS": "https://blog.rss.naver.com/hanwhaasset.xml",
    "HANARO": "https://blog.rss.naver.com/hanaro_etf.xml",
    "TIME": "https://blog.rss.naver.com/timefolioetf.xml",
    "KIWOOM": "https://blog.rss.naver.com/kiwoomammkt.xml",      # 키자매거진
    "1Q": "https://blog.rss.naver.com/1qetf.xml",
}

_RSS_MONTH = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def _rss_date(pub: str) -> str:
    """'Tue, 14 Jul 2026 06:50:03 +0000' → '2026-07-14'. 실패 시 빈 문자열."""
    try:
        parts = pub.strip().split()
        d, mon, y = int(parts[1]), _RSS_MONTH[parts[2]], int(parts[3])
        return f"{y:04d}-{mon:02d}-{d:02d}"
    except Exception:
        return ""


def _fetch_blog(brand: str, url: str, n: int = 6) -> list[dict]:
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
    root = ET.fromstring(r.content)
    posts = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        date_s = _rss_date(item.findtext("pubDate") or "")
        # 네이버 블로그 RSS는 본문 대표 이미지를 description의 <img>로 준다. 기본 크기
        # (type=s3)는 365×365 정사각형이라 카드에서 잘린다 — w2(743×418)가 유튜브
        # 썸네일과 같은 비율이다. 이 이미지는 다른 사이트 Referer로 부르면 403이라
        # 화면에서 referrerpolicy="no-referrer"로 불러야 한다.
        m = re.search(r'<img[^>]+src="([^"]+)"', item.findtext("description") or "")
        thumb = re.sub(r"\?type=\w+$", "", m.group(1)) + "?type=w2" if m else ""
        if title:
            posts.append({"brand": brand, "title": title, "link": link, "date": date_s,
                          "thumb": thumb})
        if len(posts) >= n:
            break
    return posts


def fetch_blogs(n_per_blog: int = 6) -> dict[str, list[dict]]:
    """모니터링 브랜드 공식 블로그 최신 글을 병렬 수집. 실패 브랜드는 빈 리스트."""
    out: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(_fetch_blog, b, u, n_per_blog): b for b, u in BRAND_BLOGS.items()}
        for fut, brand in futures.items():
            try:
                out[brand] = fut.result()
            except Exception:
                out[brand] = []
    return out


# ══════════════════════════════════════════════
# 판매채널 (증권·은행) 유튜브·블로그 — 키 불필요
# 채널 ID·블로그 ID는 공식 사이트 푸터 + 영상/게시물 제목으로 정체 검증 (2026-07 실측)
# 은행은 2026-11 재검증 — 금융그룹·중앙회 채널이 은행 자리에 들어가 있던 것을 바로잡았다
# (하나 → 하나금융그룹 채널, NH → 농협중앙회 채널). 그룹 채널은 골프대회·사옥 홍보 위주라
# '은행 판매채널이 ETF를 얼마나 노출하나'를 재는 데 쓸 수 없다.
# 블로그가 None인 곳은 네이버 블로그 미운영 (토스증권·신한은행·한국투자증권)
# ══════════════════════════════════════════════
PARTNER_CHANNELS = [
    {"그룹": "증권", "회사": "키움증권",     "yt": "UCsNWZNw6LB9JYjDB1SMdJsw", "blog": "kiwoomhero"},
    {"그룹": "증권", "회사": "토스증권",     "yt": "UCW_P8DTCnlDcUHRfGFwRRLA", "blog": None},
    {"그룹": "증권", "회사": "미래에셋증권", "yt": "UCz9kpnQNdgrUTeSIjiyw6Iw", "blog": "how2invest"},
    {"그룹": "증권", "회사": "삼성증권",     "yt": "UCq7h8qFlHN5FL_T6waKZllw", "blog": "samsung_fn"},
    {"그룹": "증권", "회사": "한국투자증권", "yt": "UCh_9ffn36zS3HIQCwb3pgSQ", "blog": None},
    {"그룹": "은행", "회사": "KB국민은행",   "yt": "UCHq8auIJ8ewo7iD2pqX22UA", "blog": "youngkbblog"},
    {"그룹": "은행", "회사": "신한은행",     "yt": "UC4E394G9WuS9y6SlBZslMsQ", "blog": None},
    # 유튜브: 하나은행 사이트 푸터 youtube.com/user/HanabankNewBiz (하나TV [하나은행]).
    # 블로그: kebhana_official은 0건 — 현재 운영 중인 hanabank_official로 옮겼다.
    {"그룹": "은행", "회사": "하나은행",     "yt": "UCSHbm2TrspNZ_p_yd39kMNg", "blog": "hanabank_official"},
    # 유튜브: NH농협은행 사이트가 연결한 채널. 기존 UCsR09...는 농협중앙회 채널이었다.
    {"그룹": "은행", "회사": "NH농협은행",   "yt": "UCmkkFJIalgnWovxFigYK2EA", "blog": "nhbanksns"},
    # 우리은행 공식 사이트 푸터의 SNS 링크로 확인(2026-11). 유튜브 핸들 @woori_bank는
    # 영상 0건인 별도 채널이라 쓰지 않는다 — 실제 운영 채널은 youtube.com/user/wooribank.
    {"그룹": "은행", "회사": "우리은행",     "yt": "UCcQ9V6nEYVMSRWWOrvHQqLg", "blog": "woori_official"},
]

# 판매채널에서 'ETF 마케팅'으로 셀 기준 — ETF를 직접 다룬 것만.
# 예전에는 월배당·연금투자·IRP·ISA까지 넣었는데, 은행 'ETF 관련' 7건 중 4건이 연말정산·
# 세액공제 안내였다(실측 2026-11). IRP·ISA는 ETF를 담는 그릇일 뿐 ETF 수요를 뜻하지
# 않는다 — IRP 적립금의 72%가 원리금보장형이다.
ETF_CONTENT_PAT = r"ETF|etf|상장지수|이티에프|커버드콜"

# 판매채널 뉴스 — 제목에 회사명이 있어야 남긴다. 검색어만으로는 다른 회사 기사
# ('KB국민은행 ETF'에 신한·하나 기사)나 같은 그룹 자산운용사 기사가 섞인다.
PARTNER_NEWS_NAME = {
    "KB국민은행": r"국민은행|KB국민", "신한은행": r"신한은행", "하나은행": r"하나은행",
    "NH농협은행": r"농협은행|NH농협(?!증권)", "우리은행": r"우리은행",
    "키움증권": r"키움증권|키움", "토스증권": r"토스증권", "미래에셋증권": r"미래에셋증권",
    "삼성증권": r"삼성증권", "한국투자증권": r"한국투자증권|한투증권",
}
PARTNER_NEWS_STATUS: dict[str, str] = {}


def _fetch_partner_news_one(company: str, n: int = 3, end: dt.date | None = None) -> list[dict]:
    """회사 하나의 최근 30일 ETF 기사 — 제목에 회사명과 ETF가 함께 있는 것만."""
    url = (f"https://news.google.com/rss/search?q={quote(_gnews_window(company + ' ETF when:30d', end, 30))}"
           f"&hl=ko&gl=KR&ceid=KR:ko")
    root = None
    for attempt in range(3):     # 몰아서 부르면 429·HTML 페이지가 온다
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        try:
            root = ET.fromstring(r.content)
            break
        except ET.ParseError:
            time.sleep(1.5 * (attempt + 1))
    if root is None:
        raise RuntimeError(f"HTTP {r.status_code}")
    name = re.compile(PARTNER_NEWS_NAME.get(company, re.escape(company)))
    out, seen = [], set()
    for it in root.findall(".//item"):
        raw = it.findtext("title") or ""
        title, _, source = raw.rpartition(" - ")
        title = (title or raw).strip()
        if title in seen or not name.search(title) or not re.search(ETF_CONTENT_PAT, title):
            continue
        seen.add(title)
        try:
            date = dt.datetime.strptime((it.findtext("pubDate") or "")[5:16], "%d %b %Y").date().isoformat()
        except ValueError:
            date = ""
        out.append({"title": title, "source": source.strip(), "url": it.findtext("link") or "#",
                    "date": date})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:n]


def fetch_partner_news(n_per_company: int = 3, end: dt.date | None = None) -> dict[str, list[dict]]:
    """판매채널(증권·은행) 회사별 ETF 기사. 은행은 이벤트 페이지를 읽을 수 없어(보안·
    자바스크립트) 은행의 ETF 이벤트·서비스 개편은 보도자료로 잡는 게 유일한 경로다."""
    out: dict[str, list[dict]] = {}
    PARTNER_NEWS_STATUS.clear()
    with ThreadPoolExecutor(max_workers=2) as ex:
        futures = {ex.submit(_fetch_partner_news_one, c["회사"], n_per_company, end): c["회사"]
                   for c in PARTNER_CHANNELS}
        for fut, co in futures.items():
            try:
                out[co] = fut.result()
            except Exception as e:
                out[co] = []
                PARTNER_NEWS_STATUS[co] = f"{type(e).__name__}: {e}"
    return out


def fetch_partners(n_per_source: int = 8) -> list[dict]:
    """증권·은행 채널의 유튜브 영상 + 블로그 글을 통합 피드로 수집 (날짜 내림차순).
    항목: {그룹, 회사, 소스, title, link, date, views}"""
    jobs = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        for ch in PARTNER_CHANNELS:
            jobs.append((ch, "유튜브", ex.submit(_fetch_channel_videos, ch["회사"], ch["yt"], n_per_source)))
            if ch["blog"]:
                jobs.append((ch, "블로그", ex.submit(
                    _fetch_blog, ch["회사"], f"https://blog.rss.naver.com/{ch['blog']}.xml", n_per_source)))
        feed = []
        for ch, source, fut in jobs:
            try:
                for it in fut.result():
                    feed.append({
                        "그룹": ch["그룹"], "회사": ch["회사"], "소스": source,
                        "title": it["title"],
                        "link": it.get("url") or it.get("link", ""),
                        "date": it.get("published") or it.get("date", ""),
                        "views": it.get("views", 0),
                        "thumb": it.get("thumbnail") or it.get("thumb", ""),
                    })
            except Exception:
                pass
    feed.sort(key=lambda x: x["date"], reverse=True)
    return feed


# ══════════════════════════════════════════════
# 금융 규제 동향 (금융위 보도자료 · 입법예고 + 구글 뉴스) — 키 불필요
# ※ '법령 DB'가 아니라 '발표된 규제 동향'의 부분집합이다.
#    개정 이력·시행일의 완전한 목록은 국가법령정보센터 API(OC 키 발급 필요)가 있어야 한다.
# ══════════════════════════════════════════════
FSC_BASE = "https://www.fsc.go.kr"

# 우리 사업(ETF·자본시장)에 직접 닿는 주제만 남기기 위한 필터
REG_RELEVANT = re.compile(
    r"ETF|ETN|상장지수|자본시장|금융투자|집합투자|공모펀드|사모펀드|레버리지|파생|"
    r"인덱스펀드|퇴직연금|IRP|ISA|자산운용|투자자\s?보호|증권신고서|투자광고")
# '펀드'·'지수' 단독은 정책펀드(국민성장펀드 등)·물가지수까지 걸려 오탐이 많다(실측).
# 아래에 걸리면 관련 없음으로 되돌린다.
REG_EXCLUDE = re.compile(r"국민성장펀드|정책펀드|모태펀드|성장펀드|공적자금|기금")
# 규제 문서의 성격 분류
REG_KIND = [
    ("법률", r"법률|법\s?개정|제정법"),
    ("시행령", r"시행령"),
    ("규정·고시", r"감독규정|규정|고시|시행규칙"),
    ("정책방안", r"방안|대책|로드맵|계획"),
]


def _reg_kind(title: str) -> str:
    for k, pat in REG_KIND:
        if re.search(pat, title):
            return k
    return "기타"


# 보도자료 게시판은 같은 요청에도 응답이 3~10초로 널뛴다(실측). 10초로 잡으면
# 로컬에서도 아슬아슬하고, 배포본은 해외 리전이라 왕복이 더 걸려 상시 실패한다.
# 첫 로딩에서 이 수집이 전체 실시간 수집 시간의 절반을 넘게 차지했다(실측 9.0초/16초).
# 앱이 절전에서 깨어난 직후 방문자가 그대로 기다리는 시간이라 상한을 줄인다.
# 25초×3회는 한 페이지에서만 최악 75초였다.
FSC_TIMEOUT = 10
FSC_RETRY = 2
# 수집이 실패한 주에 화면이 통째로 비지 않도록 직전 성공분을 들고 있는다
_FSC_LAST_GOOD: dict[str, list[dict]] = {}


def _fsc_page(path: str, link_pat: str, source: str, page: int) -> list[dict]:
    """금융위 게시판 한 페이지 파싱 — 제목/링크/날짜(첨부파일명 YYMMDD 또는 예고기간)."""
    from bs4 import BeautifulSoup
    r = requests.get(f"{FSC_BASE}{path}", params={"curPage": page},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=FSC_TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        if not re.search(link_pat, a["href"]):
            continue
        title = " ".join(a.get_text(" ", strip=True).split())
        title = re.sub(r"\s*\.?\s*금일 등록된 게시글$", "", title)
        if len(title) < 8 or title in seen:
            continue
        seen.add(title)
        date, period = "", ""
        card = a.find_parent(["li", "tr", "div"])
        scope = card.parent if card else None
        if scope:
            txt = scope.get_text(" ", strip=True)
            # 입법예고·규정변경예고: '예고기간 : 2026-05-22 ~ 2026-07-01'
            mp = re.search(r"예고기간\s*[:：]\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})", txt)
            if mp:
                date, period = mp.group(1), f"{mp.group(1)} ~ {mp.group(2)}"
            else:
                # 보도자료: 첨부파일명이 'YYMMDD(보도자료)…' 형태
                m = re.search(r"\b(\d{2})(\d{2})(\d{2})\s*[\(\[]", txt)
                if m:
                    date = f"20{m.group(1)}-{m.group(2)}-{m.group(3)}"
        href = a["href"].lstrip(".")
        rel = bool(REG_RELEVANT.search(title)) and not REG_EXCLUDE.search(title)
        out.append({
            "제목": title, "링크": href if href.startswith("http") else FSC_BASE + href,
            "date": date, "예고기간": period, "출처": source, "유형": _reg_kind(title),
            "관련": rel,
        })
    return out


# 게시판별 스캔 깊이 — 한 페이지 10건.
# 보도자료는 전 금융 분야가 매일 쌓여 ETF 건이 앞쪽에 몰리지만(3페이지면 충분),
# 입법예고는 건수가 적고 자본시장 관련이 뒤쪽까지 흩어져 있다 (실측: 1p 1건 → 6p 11건).
FSC_BOARDS = [
    ("/no010101", r"/no010101/\d+", "금융위 보도자료", 3),
    ("/po040301", r"po040301/view\?noticeId=\d+", "입법예고·규정변경", 6),
]


def fetch_regulations(limit: int = 12) -> tuple[list[dict], dict]:
    """금융위 보도자료 + 입법예고/규정변경예고 수집.

    반환: (목록, 출처별 상태). 상태 = {출처: {"수집": n, "관련": n, "오류": str|None}}
    수집 실패와 '수집은 됐지만 관련 건이 없음'을 화면에서 구분할 수 있어야 하므로
    예외를 삼키지 않고 사유를 함께 돌려준다.
    """
    def _page(args):
        path, pat, src, pg = args
        last = None
        for attempt in range(FSC_RETRY):   # 응답이 널뛰는 소스라 재시도가 가장 효과적
            try:
                return _fsc_page(path, pat, src, pg), None
            except Exception as e:
                last = f"{type(e).__name__}: {e}"
                time.sleep(1.5 * (attempt + 1))
        return None, last

    # 9개 페이지를 순서대로 받으면 그것만 9초다(실측). 어차피 최대 9개라 한꺼번에
    # 받는다 — '연속 2페이지가 비면 중단'하던 조기 종료는 병렬에서는 의미가 없다.
    jobs = [(path, pat, src, pg)
            for path, pat, src, pages in FSC_BOARDS for pg in range(1, pages + 1)]
    with ThreadPoolExecutor(max_workers=9) as ex:
        fetched = dict(zip(jobs, ex.map(_page, jobs)))

    items: list[dict] = []
    status: dict[str, dict] = {}
    for path, pat, src, pages in FSC_BOARDS:
        got, err, seen = [], None, set()
        for pg in range(1, pages + 1):
            rows, last = fetched[(path, pat, src, pg)]
            if rows is None:
                err = err or last
                continue
            fresh = [r for r in rows if r["제목"] not in seen]
            seen.update(r["제목"] for r in fresh)
            got += fresh
        if not got and err is None:
            # 예외 없이 0건이면 조용히 비는 것 — 사유를 남겨야 화면에서 구분된다
            err = "응답은 받았으나 목록을 찾지 못함 — 게시판 구조 변경 가능성"
        if got:
            _FSC_LAST_GOOD[src] = got
        elif _FSC_LAST_GOOD.get(src):
            # 이번엔 못 받았지만 직전 수집분이 있으면 그걸 쓴다. 규제 동향은 매일
            # 바뀌는 값이 아니라 하루 묵은 목록이 빈 화면보다 낫다.
            got = _FSC_LAST_GOOD[src]
            err = f"{err} (직전 수집분 표시)"
        status[src] = {"수집": len(got), "관련": sum(1 for r in got if r["관련"]),
                       "오류": err}
        items += got
    items.sort(key=lambda x: (x["date"] or "", x["관련"]), reverse=True)
    return items, status


# ── 국가법령정보센터 OpenAPI — 근거 법령의 현행 상태·시행일 ─────────────
# OC는 이메일 앞부분(무료 발급). 미설정 시 공개 테스트 계정으로 동작한다.
LAW_API = "https://www.law.go.kr/DRF/lawSearch.do"
# ETF 마케팅에 직접 닿는 근거 법령·규정
LAW_TARGETS = [
    ("자본시장과 금융투자업에 관한 법률", "법률"),
    ("자본시장과 금융투자업에 관한 법률 시행령", "시행령"),
    ("금융투자업규정", "행정규칙"),
    ("금융소비자 보호에 관한 법률", "법률"),
]


def _law_query(name: str, kind: str, oc: str) -> tuple[dict | None, str]:
    """법령명으로 현행 법령 1건 조회 — 공포일자·시행일자·제개정구분. 반환: (결과, 실패 사유)."""
    target = "admrul" if kind == "행정규칙" else "law"
    try:
        r = requests.get(LAW_API, params={
            "OC": oc, "target": target, "type": "XML", "query": name, "display": "5",
        }, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    except requests.RequestException:
        return None, "응답 없음(접속 차단 또는 지연)"
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return None, f"응답 형식 오류(HTTP {r.status_code})"
    # 인증 실패는 resultCode 없이 <result>사용자 정보 검증에 실패하였습니다</result>로 온다
    # (실측 2026-12-11: 공개 테스트 계정 'test'가 거부됨 — 본인 OC 필요)
    if "검증에 실패" in (root.findtext("result") or ""):
        return None, "API 인증 실패(LAW_OC 확인 필요)"
    if root.findtext("resultCode") not in (None, "00"):
        return None, f"조회 실패({(root.findtext('resultMsg') or '').strip()})"
    node = root.find("law") if target == "law" else root.find("admrul")
    if node is None:
        return None, f"검색 결과 없음({name})"

    def g(*tags):
        for t in tags:
            v = node.findtext(t)
            if v and v.strip():
                return v.strip()
        return ""

    def fmt(d):
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) == 8 and d.isdigit() else d

    return {
        "법령명": g("법령명한글", "행정규칙명"),
        "약칭": g("법령약칭명"),
        "구분": g("법령구분명", "행정규칙종류") or kind,
        "제개정": g("제개정구분명"),
        "공포일": fmt(g("공포일자", "발령일자")),
        "시행일": fmt(g("시행일자")),
        "소관": g("소관부처명"),
        "현행": g("현행연혁코드") or "현행",
        "링크": "https://www.law.go.kr" + g("법령상세링크", "행정규칙상세링크"),
    }, ""


def fetch_laws(oc: str | None = None) -> tuple[list[dict], bool, str]:
    """ETF 마케팅 근거 법령의 현행 상태. 반환: (목록, 실데이터 여부, 실패 사유).

    보도자료는 '발표'를 보여주지만 실제 규제는 **시행일**부터 적용된다.
    시행 전후로 상품 메시지가 달라져야 하므로 시행일을 함께 본다.
    oc가 없으면 환경변수 LAW_OC, 그것도 없으면 공개 테스트 계정 — 테스트 계정은 지금 거부된다."""
    oc = oc or os.environ.get("LAW_OC") or "test"
    out, why = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_law_query, n, k, oc): (n, k) for n, k in LAW_TARGETS}
        for fut in futs:
            r, reason = fut.result()
            if r and r.get("법령명"):
                out.append(r)
            elif reason and reason not in why:
                why.append(reason)
    # 시행일 임박·최신 개정 순
    out.sort(key=lambda x: x.get("시행일") or "", reverse=True)
    return out, bool(out), " · ".join(why)


def fetch_regulation_news(query: str = "ETF 규제 자본시장법 개정", limit: int = 10,
                          end: dt.date | None = None) -> list[dict]:
    """규제 관련 뉴스 (구글 뉴스 RSS) — 보도자료가 놓친 건을 보완."""
    try:
        r = requests.get(
            f"https://news.google.com/rss/search?q={quote(_gnews_window(query, end, 60))}&hl=ko&gl=KR&ceid=KR:ko",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        root = ET.fromstring(r.content)
        out = []
        for it in root.iter("item"):
            t = (it.findtext("title") or "").strip()
            if not t:
                continue
            out.append({"제목": t, "링크": (it.findtext("link") or "").strip(),
                        "date": _rss_date(it.findtext("pubDate") or ""),
                        "유형": _reg_kind(t)})
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


# ══════════════════════════════════════════════
# 네이버 데이터랩 검색 트렌드
# NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 설정 시 실데이터, 미설정 시 데모
# ══════════════════════════════════════════════
DATALAB_GROUPS = list(ISSUERS)

# 브랜드별 검색 키워드 — SOL·PLUS·ACE·RISE·TIGER는 단독어 오염이 심해(예: SOL=신한앱·솔라나)
# 'ETF' 한정어를 사용, 고유 브랜드(KODEX·HANARO)만 단독 키워드 허용 (2026-07 실측)
# TIME·KIWOOM·1Q도 단독어가 일반명사·증권사명과 겹쳐 'ETF'·운용사명으로 한정한다.
DATALAB_KEYWORDS = {
    "KODEX": ["KODEX", "코덱스 ETF"],
    "TIGER": ["TIGER ETF", "타이거 ETF"],
    "ACE": ["ACE ETF", "에이스 ETF"],
    "SOL": ["SOL ETF", "쏠 ETF"],
    "HANARO": ["HANARO", "하나로 ETF"],
    "RISE": ["RISE ETF", "라이즈 ETF"],
    "PLUS": ["PLUS ETF", "플러스 ETF"],
    "TIME": ["TIME ETF", "타임폴리오"],
    "KIWOOM": ["KIWOOM ETF", "키움투자자산운용"],
    "1Q": ["1Q ETF", "하나자산운용"],
}
_DATALAB_ANCHOR = "KODEX"  # 데이터랩 요청당 그룹 5개 제한 → 앵커+4개씩 나눠 받고 공통 앵커로 배율 보정


def _demo_datalab(n_weeks: int = 12) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    today = dt.date.today()
    rows = []
    base = {"KODEX": 82, "TIGER": 58, "ACE": 30, "SOL": 22, "HANARO": 18,
            "RISE": 26, "PLUS": 12, "TIME": 14, "KIWOOM": 9, "1Q": 7}
    for g in DATALAB_GROUPS:
        level = base.get(g, 20)
        for i in range(n_weeks - 1, -1, -1):
            d = today - dt.timedelta(weeks=i)
            level = max(4, level + rng.normal(0.3, 3))
            rows.append({"date": d.isoformat(), "group": g, "ratio": round(level, 1)})
    return pd.DataFrame(rows)


def _datalab_batch(cid, csec, start, end, groups) -> dict[str, dict]:
    """한 번의 데이터랩 요청 → {브랜드: {날짜: ratio}}."""
    body = {
        "startDate": start.isoformat(), "endDate": end.isoformat(), "timeUnit": "week",
        "keywordGroups": [{"groupName": g, "keywords": DATALAB_KEYWORDS[g]} for g in groups],
    }
    r = requests.post(
        "https://openapi.naver.com/v1/datalab/search", json=body,
        headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": csec,
                 "Content-Type": "application/json"}, timeout=10,
    )
    r.raise_for_status()
    return {res["title"]: {pt["period"]: pt["ratio"] for pt in res["data"]}
            for res in r.json()["results"]}


def fetch_datalab(client_id: str | None = None, client_secret: str | None = None,
                  asof: dt.date | None = None) -> tuple[pd.DataFrame, bool]:
    """네이버 데이터랩 주간 검색량 (모니터링 브랜드 전체). 반환: (데이터, 실데이터 여부).

    데이터랩은 요청당 키워드 그룹 5개 제한 + 요청마다 최대값=100으로 따로 정규화되므로,
    요청마다 공통 앵커(KODEX)를 넣고 앵커 수준이 첫 요청과 같도록 나머지를 배율 보정한다."""
    cid = client_id or os.environ.get("NAVER_CLIENT_ID")
    csec = client_secret or os.environ.get("NAVER_CLIENT_SECRET")
    if not (cid and csec):
        return _demo_datalab(), False
    try:
        today = asof or dt.date.today()      # 과거 주차 보기면 그 주 기준
        end = today - dt.timedelta(days=today.weekday() + 1)  # 지난 일요일 — 미완결 주 왜곡 방지
        start = end - dt.timedelta(weeks=12)
        others = [b for b in DATALAB_GROUPS if b != _DATALAB_ANCHOR]
        # 앵커 + 4개씩 — 브랜드가 늘어도 요청당 5개 제한을 넘지 않는다(10개 → 3회)
        batches = [[_DATALAB_ANCHOR] + others[i:i + 4] for i in range(0, len(others), 4)]
        results = [_datalab_batch(cid, csec, start, end, b) for b in batches]

        a1 = results[0][_DATALAB_ANCHOR]
        rows = [{"date": p, "group": _DATALAB_ANCHOR, "ratio": round(v, 2)} for p, v in a1.items()]
        for batch, d in zip(batches, results):
            a = d[_DATALAB_ANCHOR]
            common = [p for p in a1 if p in a and a[p] > 0]
            k = (sum(a1[p] for p in common) / sum(a[p] for p in common)) if common else 1.0
            for g in batch[1:]:
                for p, v in d[g].items():
                    rows.append({"date": p, "group": g, "ratio": round(v * k, 2)})
        return pd.DataFrame(rows), True
    except Exception:
        return _demo_datalab(), False


# ══════════════════════════════════════════════
# DiD 재설계 — KODEX 처치군 고정 · 경쟁 ETF 평균 대조군
# 베이스라인 13주 평균 + 라플라스 스무딩 + Z-score → Sigmoid 0~100점
# ══════════════════════════════════════════════
LAPLACE_ALPHA = 10.0   # 억원 — 소형 ETF 변화율 폭발 방지
# 기준선(평소 수준) — 집행 전 13주(한 분기) 평균. 2026-12-11 8주에서 바꿨다.
# 실측(KODEX 72개 × 각 주를 가상 집행 주로 둔 비교): 이벤트가 없는 주를 '이례적으로
# 강함'(z≥1.65, 이론상 5%)으로 판정한 비율이 1주 이벤트 8.6%→6.2%, 4주 이벤트
# 15.4%→10.2%로 줄었다. 점수 상관 0.92~0.95, 측정 가능 건수는 같았다(집행 전 데이터가
# 13주보다 짧으면 있는 만큼 쓴다). 국면 판정의 13주와도 기간이 맞는다.
BASELINE_WEEKS = 13
# 평소 변동폭(z의 분모)을 재는 기간 — 기준선과 같은 집행 전 13주. 주 경로(did_latest)는
# event_study의 집행 전 구간을 그대로 쓰므로 원래 이 값이었고, 예비 경로(did_score)만
# 근거 없는 15주를 쓰며 화면도 15주로 적고 있었다(2026-12-11 정리).
ZSCORE_WINDOW = BASELINE_WEEKS
# 점수를 낼 최소 표본. 4주로 잰 표준편차는 오차가 40%대라 z가 사실상 난수가 된다 —
# 실측 2026-08-08: 참조 6주면 KODEX 반도체 점수가 90점, 8주 이상이면 62~68점으로
# 안정된다(폭 29점 → 6점). 계산 방식(평균·표준편차)의 문제가 아니라 표본 수 문제라,
# 중앙값 중심이나 MAD로 바꿔도 나아지지 않았다.
ZSCORE_MIN_HIST = 8


# ── 마케팅 이벤트 탐지 — DiD의 '처치'를 채널 수집물에서 정의한다 ──────────
# 배너·유튜브·블로그 제목이 특정 ETF를 지목하면 그 주차를 개입 시점으로 본다.
# ETF명 매칭은 '정확일치'만 허용 — 부분일치를 허용하면
# 'KODEX 200커버드콜액티브'가 별개 상품인 'KODEX 200'에 붙어 분석이 오염된다(실측 확인).
# 브랜드 접두 상품명 — 배너가 '무엇을' 주목하는지 뽑는 데 쓴다.
# TIME은 TIMEFOLIO의 리브랜딩 표기라 함께 받는다. KIWOOM·1Q는 2026-12 추가.
# 브랜드 + (붙어 있는 수식어) + 공백 + 한 토큰.
# 두 토큰을 받으면 'HANARO 미국AI광통신TOP10 미국'처럼 뒤 설명문까지 삼킨다.
# 대신 'RISE미국 우주&로봇TOP2'처럼 브랜드에 글자가 붙는 표기를 흡수한다.
_BRAND_PROD = re.compile(
    r"(?:KODEX|TIGER|ACE|SOL|HANARO|RISE|PLUS|TIMEFOLIO|TIME|KIWOOM|1Q)"
    r"[가-힣A-Za-z0-9&\+\.]*\s?[가-힣A-Za-z0-9&\+\.]+")


def banner_focus(title: str) -> str:
    """배너가 주목하는 대상 — 상품명이 있으면 상품명, 없으면 테마 키워드.

    'TIGER ETF'처럼 브랜드 일반 언급은 상품이 아니므로 테마로 넘긴다."""
    m = _BRAND_PROD.search(title or "")
    if m:
        raw = re.sub(r"\s*ETF\s*$", "", m.group(0).strip())
        # 브랜드명만 남거나 'TIGER ETF' 꼴이면 상품 지목이 아니다
        tail = re.sub(r"^(?:KODEX|TIGER|ACE|SOL|HANARO|RISE|PLUS|TIMEFOLIO|TIME|KIWOOM|1Q)", "", raw).strip()
        if len(tail) >= 2 and not tail.upper().startswith("ETF"):
            return raw
    for kw, pat in NEWS_KW_PATTERNS:
        if re.search(pat, title or ""):
            return kw
    # 상품도 테마도 없으면 브랜드가 스스로 붙인 카테고리 라벨을 쓴다 ('[ETF 포트폴리오] …')
    m = re.match(r"\s*\[([^\]]{2,16})\]", title or "")
    return m.group(1).strip() if m else ""


_ETF_MENTION = re.compile(r"KODEX\s+[가-힣A-Za-z0-9&\+\.]+(?:\s*[가-힣A-Za-z0-9&\+\.]+)?")
_TICKER_PAT = re.compile(r"종목\s?코드\s*[:：]?\s*([0-9A-Z]{6})")

# 이벤트 제목이 상품명을 그대로 쓰지 않는 경우가 있다.
#   'KODEX 한국, 미국 반도체 ETF 투자 이벤트'  → 한국 반도체 + 미국 반도체 두 상품
#   'KODEX 미국대표지수 ETF 적립식 매수 이벤트'  → 미국 대표지수 상품군
# 정규식으로 추측하면 'KODEX 한국' 같은 없는 상품이 만들어지므로(실측 2026-08-08),
# 사람이 확인한 매핑만 여기에 명시한다. 유니버스에 없는 이름은 자동으로 버려진다.
EVENT_ALIASES: list[tuple[re.Pattern, list[str]]] = [
    (re.compile(r"한국.{0,6}미국\s*반도체"), ["KODEX 반도체", "KODEX 미국반도체"]),
    (re.compile(r"미국\s*대표지수"), ["KODEX 미국S&P500", "KODEX 미국나스닥100"]),
]


def match_etfs(title: str, uni: dict[str, str]) -> tuple[list[str], str]:
    """제목에서 실제 ETF를 찾는다. 반환: (상품명 목록, 판별근거)

    정규식으로 'KODEX + 다음 한두 단어'를 잘라 쓰면 없는 상품을 만들어낸다.
    실측: 'KODEX 한국, 미국 반도체 ETF 투자 이벤트' → 'KODEX 한국',
         'KODEX 분배금 인증 이벤트' → 'KODEX 분배금 인증'.
    그래서 순서를 뒤집는다 — 실제 상장 목록에 있는 이름이 제목에 있는지 본다.

    1) 유니버스 이름이 제목에 등장하는지 (긴 이름 우선, 복수 매칭 허용)
    2) 없으면 제목의 종목코드로 (신규 상장은 유니버스에 아직 없다)
    3) 그래도 없으면 상품을 특정할 수 없는 브랜드 이벤트로 본다
    """
    nt = _norm_etf(title or "")
    hits, taken = [], ""
    for key in sorted(uni, key=len, reverse=True):
        if len(key) < 8 or key not in nt:      # 'KODEX200' 같은 짧은 키는 오탐이 많다
            continue
        if key in taken:                        # 더 긴 이름에 이미 포함됨
            continue
        hits.append(uni[key])
        taken += key
    if hits:
        return hits, "이름"
    for pat, names in EVENT_ALIASES:
        if pat.search(title or ""):
            live = [n for n in names if _norm_etf(n) in uni]
            if live:
                return live, "매핑"
    m = _TICKER_PAT.search(title or "")
    if m:
        return [], "코드"
    return [], "미상"


def _norm_etf(name: str) -> str:
    return re.sub(r"[\s·\-]|ETF", "", name).upper()


def week_label_of(date_str: str) -> str:
    """ISO 날짜 → 주차 라벨('7월 3주'). etf_flows의 주차와 같은 규칙.

    라벨은 '그 주의 금요일'로 매긴다. 날짜 자체로 매기면 월~목이 한 주 앞으로
    밀린다 — 2026-07-14(화)는 '7월 2주'가 되지만, 같은 주 금요일(07-17)로 매기는
    유입 데이터에서 그 주는 '7월 3주'다. 캠페인 개입 주차가 유입 시계열의 다른
    주를 가리켜, 개입이 수집 시작보다 앞서는 문장이 나왔다(실측 2026-08-08).
    """
    try:
        d = dt.date.fromisoformat(date_str[:10])
    except Exception:
        return ""
    fri = d + dt.timedelta(days=4 - d.weekday()) if d.weekday() <= 4 else d
    return f"{fri.month}월 {(fri.day - 1) // 7 + 1}주"


# 이벤트 — 투자자에게 리워드를 걸고 행동(매수·응모·인증)을 요구하는, 돈이 드는 판촉.
# 마케팅은 이보다 넓다: 블로그 글·영상도 마케팅이지만 비용 규모가 달라 이벤트가 아니다.
# 블로그 글 한 편과는 성격이 다르다: 비용이 들고, 기간이 정해지고, 순매수를 직접 겨냥한다.
_EVENT_PAT = re.compile(
    r"이벤트|응모|추첨|경품|증정|사은|캐시백|리워드|인증|퀴즈|룰렛|"
    r"적립식\s?매수|매수\s?챌린지|선착순")
# 콘텐츠 푸시 — 리워드 없이 상품을 알리는 집행(신규상장 안내 배너, 상품 소개 글·영상).
# 마케팅이 아닌 건 아니지만 이벤트와 같은 칸에 세면 집행 규모를 부풀린다.
_LAUNCH_PAT = re.compile(r"신규\s?상장|출시|런칭|특별\s?분배|오픈|사전\s?예약")
# 정기물 — 특정 상품 푸시가 아니라 매주·매분기 반복되는 리포트류. DiD의 '개입'으로 볼 수 없다.
# ※ '팩트체크' 같은 순회 시리즈는 회차마다 다른 상품을 다루므로(실측 확인) 정기물이 아니라 캠페인이다.
_ROUTINE_PAT = re.compile(r"WEEKLY|주간|월간|분기|성과\s?리뷰|운용\s?계획|시황|랭킹|리포트", re.I)

# 마케팅 유형. DiD는 이 중 이벤트만 처치로 본다 — 콘텐츠는 ② 채널 모니터링에서 본다.
EVENT, CONTENT = "이벤트", "콘텐츠"
BRAND = "브랜드이벤트"      # 상품을 특정할 수 없는 이벤트 — 상품 캠페인으로 세지 않는다
CAMPAIGN_TYPES = (EVENT, CONTENT)


def classify_marketing_events(events: list[dict]) -> list[dict]:
    """수집 건을 이벤트 / 콘텐츠 / 정기 / 단순언급으로 분류하고 '유형'·'근거'를 채운다.

    이벤트와 콘텐츠를 나누는 이유: 매수·인증 이벤트는 리워드를 걸고 투자자에게
    행동을 요구하는 판촉이고, 블로그 소개 글은 인지도 콘텐츠다. 같은 칸에 세면
    '캠페인 5종'처럼 판촉 규모가 부풀려진다. 둘 다 개입이지만 급이 다르다.

    이벤트   = 운용사 이벤트 보드 등재(기간 고지) 또는 제목에 판촉 신호어
    콘텐츠   = ① 신규상장·출시 안내 등 상품 푸시 신호어
               ② 같은 ETF가 7일 이내에 2개 이상 채널에 등장(집중 집행)
    정기     = 주간·분기 리포트 등 평소 반복 포맷 → 개입이 아니므로 DiD 제외
    단순언급 = 1개 채널 단발 등장 (교육 콘텐츠에 예시로 언급된 경우 등)"""
    def _d(s):
        try:
            return dt.date.fromisoformat(s[:10])
        except Exception:
            return None

    by_etf: dict[str, list[dict]] = {}
    for e in events:
        by_etf.setdefault(e["표기명"], []).append(e)

    multi = set()
    for evs in by_etf.values():
        for i, a in enumerate(evs):
            da = _d(a["date"])
            if da is None:
                continue
            chans = {b["채널"] for b in evs
                     if _d(b["date"]) and abs((da - _d(b["date"])).days) <= 7}
            if len(chans) >= 2:
                multi.add(id(a))

    for e in events:
        title = e.get("제목", "")
        # 상품을 특정하지 못한 건 상품 캠페인이 아니다. 예전에는 정규식이 'KODEX 한국'
        # 같은 없는 이름을 만들어 이벤트 수를 부풀렸다(실측 2026-08-08).
        if not e.get("상품특정", True):
            e["유형"], e["근거"] = BRAND, "상품 미특정 — 브랜드 이벤트"
            continue
        # 이벤트 보드 출처는 추정이 아니라 운용사가 직접 고지한 집행이다 — 최상위 근거
        if e.get("채널") == "이벤트 보드":
            e["유형"] = EVENT
            e["근거"] = (f'이벤트 {e.get("시작","")}~{e.get("종료","")}'
                        if e.get("시작") else "이벤트 보드")
        elif _EVENT_PAT.search(title):
            e["유형"], e["근거"] = EVENT, "판촉 신호어"
        elif _LAUNCH_PAT.search(title):
            e["유형"], e["근거"] = CONTENT, "상품 푸시 신호어"
        elif id(e) in multi:
            e["유형"], e["근거"] = CONTENT, "복수 채널 동시 집행"
        elif _ROUTINE_PAT.search(title):
            e["유형"], e["근거"] = "정기", "정기 리포트 포맷"
        else:
            e["유형"], e["근거"] = "단순언급", "단발 언급"
    return events


def detect_marketing_events(banners: list[dict], videos: list[dict], posts: list[dict],
                            universe: list[str] | None = None,
                            events_board: list[dict] | None = None) -> list[dict]:
    """채널 수집물에서 ETF를 지목한 마케팅 이벤트를 추출.

    반환: [{ETF, 표기명, 주차, date, 채널, 제목, 링크, 분석가능}] — 날짜 내림차순.
    분석가능=False는 순매수 유니버스에 없는 ETF(=DiD 계산 불가, 데이터 연동 필요).

    events_board(운용사 이벤트 보드)는 다른 소스와 성격이 다르다 — 배너·영상·글은
    '언제 올라왔나'만 알 수 있어 개입 시점을 수집일로 근사하지만, 이벤트는 집행
    시작일·종료일이 명시돼 있다. 그래서 개입 주차를 시작일로 잡고 구간을 함께 싣는다."""
    uni = {_norm_etf(n): n for n in (universe if universe is not None else kodex_etfs())}
    src = []
    for b in banners or []:
        src.append(("홈페이지", b.get("제목", ""), b.get("링크", ""), b.get("date", ""), None))
    for v in videos or []:
        src.append(("유튜브", v.get("title", ""), v.get("url", ""), v.get("published", ""), None))
    for p in posts or []:
        src.append(("블로그", p.get("title", ""), p.get("link", ""), p.get("date", ""), None))
    for e in events_board or []:
        # 개입 시점 = 이벤트 시작일 (수집일이 아니다)
        src.append(("이벤트 보드", e.get("제목", ""), e.get("링크", ""), e.get("시작", ""), e))

    events = []
    for channel, title, link, date, meta in src:
        if "KODEX" not in (title or "").upper():
            continue
        names, how = match_etfs(title, uni)
        if not names:
            # 상품을 특정하지 못한 건 억지로 이름을 만들지 않는다. 신규 상장은
            # 유니버스에 아직 없으므로 제목의 표기를 그대로 쓰되 미확인으로 남긴다.
            m = _ETF_MENTION.search(title or "")
            raw = re.sub(r"\s*ETF\s*$", "", m.group(0).strip()) if m else ""
            tail = raw[len("KODEX"):].strip() if raw else ""
            if how == "코드" and len(tail) >= 2:
                names = [raw]                   # 종목코드가 있으면 실제 상품이다
            else:
                names = [""]                    # 상품 특정 불가
        for nm in names:
            # 상품을 특정하지 못한 건 제목을 그대로 보여준다 — '(브랜드 이벤트)'로
            # 뭉치면 서로 다른 이벤트가 한 줄로 합쳐져 무엇인지 알 수 없다.
            label = nm or re.sub(r"\s+", " ", (title or "").strip())[:40] or "브랜드 이벤트"
            row = {
                "ETF": label, "표기명": label,
                "채널": channel, "제목": title, "링크": link,
                "date": (date or "")[:10], "주차": week_label_of(date or ""),
                "분석가능": bool(nm) and _norm_etf(nm) in uni,
                "상품특정": bool(nm),
            }
            if meta:
                row.update({"시작": meta.get("시작", ""), "종료": meta.get("종료", ""),
                            "상태": meta.get("상태", "")})
            events.append(row)
    classify_marketing_events(events)
    events.sort(key=lambda e: e["date"], reverse=True)
    return events


# 마케팅 집행 최소 규모(순자산, 억). 국면이 좋아도 상품이 작으면 회수가 안 된다.
# 운용보수는 순자산에 비례한다. 국내 섹터 ETF 총보수는 대략 0.15~0.45%라
# 순자산 1,000억이면 연 1.5~4.5억이고, 캠페인으로 50%를 키워도 증분은 연 1~2억이다.
# 캠페인 한 건 비용이 그 수준이므로 1,000억이 회수 가능성의 현실적인 하한이다.
# (예전 하한 300억은 증분이 연 5천만원도 안 돼 사실상 회수가 불가능했다.)
AUM_MARKETABLE = 1000.0
AUM_COMFORTABLE = 3000.0     # 이 이상이면 규모 제약 없음


def expansion_marketing_candidates(board: list[dict], is_marketed, aum_of, tv_of):
    """확산기 섹터 중 마케팅 후보. 반환: (후보 목록, 제외 {사유: [섹터]}).

    필터는 둘뿐이다 — ① 국면이 확산기 ② KODEX 상품 순자산이 집행 하한 이상.
    순서는 거래대금(20거래일 평균)이 큰 순.

    태동기가 아니라 확산기인 이유: 마케팅이 바꿀 수 있는 건 '어느 브랜드를
    사느냐'다. 태동기엔 그 테마를 사려는 투자자가 아직 없고, 확산기엔 테마를
    정한 투자자가 KODEX와 경쟁 상품 사이에서 고르고 있다. 후보를 제안하는
    단계라 조건을 더 얹지 않는다 — 집행 여부는 담당자가 예산에 맞춰 정한다.
    """
    cands, dropped = [], {}
    for r in board:
        if r.get("단계") != "확산기":
            continue
        sec, kodex = r["섹터"], (r.get("KODEX") or "").strip()
        if not kodex:
            dropped.setdefault("상품 없음", []).append(sec)
            continue
        aum = aum_of(kodex)
        if aum is None:
            # 상품명은 있는데 순자산이 안 잡힌다 = 상장폐지·개명 가능성
            dropped.setdefault("순자산 조회 불가", []).append(sec)
            continue
        if aum < AUM_MARKETABLE:
            dropped.setdefault("규모 미달", []).append(sec)
            continue
        cands.append({"섹터": sec, "kodex": kodex, "순자산억": aum,
                      "거래대금억": tv_of(kodex), "집행중": bool(is_marketed(kodex)),
                      "RS수준": r.get("RS수준"), "RS모멘텀": r.get("RS모멘텀")})
    cands.sort(key=lambda c: -(c["거래대금억"] or 0))
    return cands, dropped


# 신규 출시 판정 기준 — 공백이라고 다 채울 일이 아니다. 출시 후 모을 수 있어야 한다.
# 테마 시장 규모(경쟁사 순자산 합, 억). 이 미만이면 수요 자체가 작다.
# 1,000억인 이유: KODEX는 늦게 들어가도 시장을 많이 가져온다. 같은 기초지수에 경쟁사보다
# 늦게 상장한 KODEX 15개의 현재 점유율 중앙값 66%, 먼저 나온 경쟁 상품 합이 3,000억 미만이던
# 13개의 KODEX 순자산 중앙값 714억(2026-12-11 실측). 상장폐지된 상품은 목록에 없어 낙관적인 값이다.
# (예전엔 '3,000억 + 유입 플러스' 또는 '1,000억 + 13주 유입이 규모의 30% 이상' 두 갈래였는데,
#  2,132억에 +411억이 들어온 시장은 떨어지고 3,000억에 +1억인 시장은 통과하는 식으로 뒤집혔다.)
GAP_MARKET_VIABLE = 1000.0


# ── 신규 ETF 출시 후보 — 태동·확산 섹터에서 '경쟁사엔 있고 KODEX엔 없는' 세부 테마
# 예전 방식(상품명 단어로 테마×시장 칸을 나눠 KODEX 없는 칸 찾기)은 칸이 굵어
# 9주 동안 공백 목록이 같았고, 20칸 중 17칸은 국면을 몰라 국면이 바뀌어도 후보가
# 그대로였다(11월 2주~12월 1주 5주 연속 '미국 팩터·스타일'). 칸이 굵어 진짜
# 공백도 놓쳤다 — 성장주·가치주·동일가중을 한 칸에 묶고, 반대로 '은행고배당'은
# 배당 칸으로 보내 KODEX 배당 상품이 있다는 이유로 지웠다.
# 이제 국면이 이미 계산된 섹터에서 출발해 실제 구성종목으로 판단한다.
NICHE_STAGES = ("태동기", "확산기")   # 출시 리드타임 3~6개월 — 상장 즈음 확산기에 들 섹터
NICHE_MEMBER_MIN = 60.0    # 섹터 구성종목 비중이 이 이상이면 그 섹터 상품으로 본다
NICHE_SAME_AS_KODEX = 70.0  # KODEX 어느 상품과 이만큼 겹치면 이미 있는 상품 (DiD 대조군 OVERLAP_MIN과 같은 선)
NICHE_CLUSTER_MIN = 50.0   # 경쟁 상품끼리 이만큼 겹치면 같은 세부 테마로 묶는다
NICHE_CORR_SAME = 0.95     # 해외 상품: KODEX와 일별 수익률 상관이 이 이상이면 같은 상품
NICHE_CORR_CLUSTER = 0.90
NICHE_FLOW_WEEKS = 13          # 최근 한 분기 — 섹터 보드 수급·RS모멘텀 중기와 같은 기간
# KIS는 해외 자산 구성종목을 주지 않아 혼합 상품은 국내분만 100%로 잡힌다
# (실측: ACE 구글밸류체인액티브 = SK하이닉스 100%). 국내 섹터 판정에서 뺀다.
_NICHE_OVERSEAS = re.compile(r"글로벌|미국|구글|애플|엔비디아|테슬라|일라이릴리|대만|아시아|"
                             r"중국|차이나|일본|인도|베트남|유럽|월드")
_NICHE_EXCLUDE = re.compile(r"인버스|레버리지|2X|3X|곱버스|선물|합성|채권")


def _niche_wrap(name: str) -> str:
    """같은 종목을 담아도 커버드콜은 다른 상품이다 — 비교는 같은 포장끼리만."""
    return "커버드콜" if "커버드콜" in name else "일반"


def _niche_label(name: str) -> str:
    """대표 상품명에서 브랜드만 떼어 가칭으로 쓴다(예: TIGER 바이오TOP10 → 바이오TOP10)."""
    b = etf_brand_of(name)
    return name[len(b):].strip() if b and name.startswith(b) else name


def launch_niche_review(board: list[dict], flows: dict, holdings: dict, rosters: list[dict],
                        rets: dict | None = None) -> tuple[list[dict], dict]:
    """태동·확산 섹터의 '경쟁사엔 있고 KODEX엔 없는' 세부 테마를 찾아 판정한다.

    holdings = {티커: {종목코드: 비중%}} · rets = {티커: 일별 수익률 ndarray}
    반환: (판정 목록 — 출시 검토 먼저, 섹터 요약 {섹터: 국면·상품 수·공백 수})

      1. 섹터 상품 — 국내 섹터는 구성종목의 NICHE_MEMBER_MIN% 이상이 그 섹터 종목인 ETF.
                     해외 섹터는 테마×시장이 그 섹터에 대응하는 ETF.
      2. KODEX 공백 — KODEX 어느 상품과도(같은 포장끼리) 구성 겹침 70% 미만,
                     해외는 수익률 상관 0.95 미만.
      3. 세부 테마 — 공백 상품끼리 겹침 50% 이상(해외는 상관 0.9 이상)이면 하나로 묶는다.
      4. 계열 보유 — 묶음 안 상품 하나라도 삼성 계열(KoAct) 상품과 겹침 70% 이상
                     (해외는 상관 0.95 이상)이면 그룹이 이미 그 테마를 운용 중이라 뺀다.
      5. 시장성 — 경쟁사가 실제로 모은 돈과 지금 들어오는 돈으로 판정한다.
           출시 검토: 규모 1,000억 이상 + 13주 순유입 플러스
           관찰     : 규모는 되는데 자금이 정체·유출
           보류     : 규모가 작다
    """
    # 시장대표(코스피·200 등)는 삼성전자·하이닉스 비중 때문에 IT 섹터 상품처럼 잡힌다
    # (실측: TIME 코스피액티브가 정보기술 출시 후보로 올라옴) — 섹터 상품이 아니다.
    etfs = [e for e in flows.get("etfs", []) if not _NICHE_EXCLUDE.search(e["종목명"])
            and classify_etf(e["종목명"])[0] != "시장대표"]
    # 삼성 계열(KoAct) — 경쟁 상품이 아니라 '우리 라인업'. 섹터 배정에만 함께 넣는다.
    affs = [e for e in flows.get("계열etfs", []) if not _NICHE_EXCLUDE.search(e["종목명"])
            and classify_etf(e["종목명"])[0] != "시장대표"]
    aff_names = {e["종목명"] for e in affs}
    weeks = flows.get("weeks", [])[-NICHE_FLOW_WEEKS:]

    def flow(e):
        return sum((w.get("순유입억") or 0) for w in e.get("주간", []) if w.get("주차") in weeks)

    def ov(a, b):
        ha, hb = holdings.get(a), holdings.get(b)
        if not ha or not hb:
            return None
        return sum(min(w, ha[c]) for c, w in hb.items() if c in ha)

    def corr(a, b):
        if not rets:
            return None
        ra, rb = rets.get(a), rets.get(b)
        if ra is None or rb is None:
            return None
        m = ~(np.isnan(ra) | np.isnan(rb))
        if int(m.sum()) < CORR_MIN_OBS:
            return None
        return float(np.corrcoef(ra[m], rb[m])[0, 1])

    stage_of = {r["섹터"]: r.get("단계", "") for r in board}
    targets = [s for s in rosters if stage_of.get(s["섹터"]) in NICHE_STAGES]
    kodex = [e for e in etfs if e["운용사"] == "KODEX"]
    domestic = [e for e in etfs + affs if not _NICHE_OVERSEAS.search(e["종목명"])
                and classify_etf(e["종목명"])[1] == "한국" and holdings.get(e["티커"])]

    # 1) 상품 → 섹터. 한 상품이 여러 섹터에 걸치면(반도체·정보기술) 비중이 가장 큰 곳 하나로
    home: dict[str, tuple[str, float]] = {}
    for s in targets:
        codes = {x.get("티커") for x in s.get("종목", []) if x.get("티커")}
        if codes:   # 국내 섹터 — 구성종목 비중
            for e in domestic:
                h = holdings[e["티커"]]
                sh = sum(w for c, w in h.items() if c in codes)
                # 비중만 보면 삼성전자·하이닉스를 크게 담은 대형주 분산 상품(ESG 등)이
                # 정보기술 상품으로 잡힌다 — 종목 수로도 절반 이상이 섹터 종목이어야 한다
                cnt = sum(1 for c in h if c in codes) / len(h)
                if (sh >= NICHE_MEMBER_MIN and cnt >= 0.5
                        and sh > home.get(e["종목명"], ("", -1))[1]):
                    home[e["종목명"]] = (s["섹터"], sh)
        else:       # 해외 섹터 — 테마×시장 대응
            for e in etfs + affs:
                t, m = classify_etf(e["종목명"])
                if sector_for(t, m) == s["섹터"] and e["종목명"] not in home:
                    home[e["종목명"]] = (s["섹터"], None)

    by_name = {e["종목명"]: e for e in etfs + affs}
    summary, out = {}, []
    for s in targets:
        sec = s["섹터"]
        overseas = not any(x.get("티커") for x in s.get("종목", []))
        members = [by_name[n] for n, (h, _) in home.items() if h == sec]
        # 2) KODEX 공백 — 가장 가까운 KODEX 상품을 근거로 남긴다
        gaps = []
        for e in members:
            if e["운용사"] == "KODEX" or e["종목명"] in aff_names:
                continue
            best, best_k = None, ""
            # 해외는 같은 섹터 KODEX 상품하고만 잰다. 수익률 상관은 시장 전체가 같이
            # 움직이면 높게 나와, 전 상품과 비교하면 'KODEX 모멘텀주'가 가장 가깝다고 나온다.
            pool = [m for m in members if m["운용사"] == "KODEX"] if overseas else kodex
            for k in pool:
                if _niche_wrap(k["종목명"]) != _niche_wrap(e["종목명"]):
                    continue
                v = corr(e["티커"], k["티커"]) if overseas else ov(e["티커"], k["티커"])
                if v is not None and (best is None or v > best):
                    best, best_k = v, k["종목명"]
            same = NICHE_CORR_SAME if overseas else NICHE_SAME_AS_KODEX
            if best is None or best < same:
                gaps.append((e, best, best_k))
        summary[sec] = {"국면": stage_of.get(sec, ""), "공백": len(gaps),
                        "상품": sum(1 for m in members if m["종목명"] not in aff_names)}
        # 계열 상품 비교 대상 — 해외는 KODEX와 같은 이유로 같은 섹터 안에서만 잰다
        # 국내는 국내 계열 상품만 — 해외 혼합 상품은 KIS가 국내분만 줘 100%로 잡히므로
        # (KoAct 글로벌AI메모리반도체액티브 = 하이닉스·삼성전자) 국내 상품과 겹침이 부풀려진다
        aff_pool = [m for m in members if m["종목명"] in aff_names] if overseas else \
            [a for a in domestic if a["종목명"] in aff_names]
        # 3) 묶기 — 가장 큰 상품을 대표로 세우고, 대표와 직접 겹치는 것만 붙인다.
        #    겹치는 것끼리 이어 붙이면(A~B, B~C → A~C) 사슬처럼 번져, 바이오 대형주
        #    TOP10과 기술이전 바이오가 한 묶음이 됐다(실측 9종).
        link = NICHE_CORR_CLUSTER if overseas else NICHE_CLUSTER_MIN
        left = sorted(gaps, key=lambda g: -(g[0].get("순자산억") or 0))
        while left:
            lead_g = left.pop(0)
            group = [lead_g]
            for o in left[:]:
                if _niche_wrap(o[0]["종목명"]) != _niche_wrap(lead_g[0]["종목명"]):
                    continue   # 커버드콜과 일반 상품은 같은 종목을 담아도 다른 상품
                v = (corr(lead_g[0]["티커"], o[0]["티커"]) if overseas
                     else ov(lead_g[0]["티커"], o[0]["티커"]))
                if v is not None and v >= link:
                    left.remove(o); group.append(o)
            lead, near, near_k = group[0]
            size = sum((g[0].get("순자산억") or 0) for g in group)
            f12 = sum(flow(g[0]) for g in group)
            rate = f12 / size if size > 0 else 0.0
            # 4) 계열 보유 — 묶음 안 어느 상품이든 KoAct와 사실상 같으면 그룹이 이미
            #    그 테마에 있다. 상품 단위로만 거르면 겹침이 66%인 대표 하나만 남아
            #    '규모 작음 보류'로 보여, 진짜 사유가 가려진다(실측: K바이오액티브).
            aff_hit, aff_v = None, None
            for g in group:
                for a in aff_pool:
                    if _niche_wrap(a["종목명"]) != _niche_wrap(g[0]["종목명"]):
                        continue
                    v = corr(g[0]["티커"], a["티커"]) if overseas else ov(g[0]["티커"], a["티커"])
                    if v is not None and v >= (NICHE_CORR_SAME if overseas else NICHE_SAME_AS_KODEX) \
                            and (aff_v is None or v > aff_v):
                        aff_hit, aff_v = a, v
            if aff_hit:
                _how = (f"수익률 상관 {aff_v:.2f}" if overseas else f"구성 겹침 최대 {aff_v:.0f}%")
                verdict, why = "계열 보유", (
                    f"계열사 {AFFILIATE_BRANDS.get(aff_hit['운용사'], aff_hit['운용사'])}이 같은 테마를 "
                    f"운용 중입니다 — {aff_hit['종목명']} {(aff_hit.get('순자산억') or 0):,.0f}억 · {_how}")
            elif size >= GAP_MARKET_VIABLE and f12 > 0:
                verdict, why = "출시 검토", (f"경쟁 {len(group)}종이 {size:,.0f}억을 모았고 "
                                             f"최근 {len(weeks)}주에도 {f12:+,.0f}억이 들어왔습니다")
            elif size >= GAP_MARKET_VIABLE:
                verdict, why = "관찰", (f"{size:,.0f}억 규모이나 최근 {len(weeks)}주 순유입 "
                                        f"{f12:+,.0f}억으로 자금이 들어오지 않습니다")
            else:
                verdict, why = "보류", f"경쟁 {len(group)}종 합계 {size:,.0f}억으로 시장이 작습니다"
            near_txt = ("" if not near_k else
                        (f"{near_k} · 수익률 상관 {near:.2f}" if overseas
                         else f"{near_k} · 구성 겹침 {near:.0f}%"))
            out.append({
                "섹터": sec, "국면": stage_of.get(sec, ""), "가칭": f"KODEX {_niche_label(lead['종목명'])}",
                "대표": lead["종목명"], "판정": verdict, "근거": why,
                "시장규모억": size, "유입억": f12, "유입률": rate,
                "상품": [{"종목명": g[0]["종목명"], "순자산억": g[0].get("순자산억") or 0,
                          "유입억": flow(g[0])} for g in group],
                "최근접KODEX": near_txt,
                "계열상품": aff_hit["종목명"] if aff_hit else "",
                "계열순자산억": (aff_hit.get("순자산억") or 0) if aff_hit else 0,
                "계열유사": _how if aff_hit else "",     # '구성 겹침 최대 76%' / '수익률 상관 0.97'
            })
    rank = {"출시 검토": 0, "관찰": 1, "계열 보유": 2, "보류": 3}
    out.sort(key=lambda x: (rank[x["판정"]], -x["유입억"] if x["판정"] == "출시 검토" else -x["시장규모억"]))
    return out, summary


def dedupe_campaigns(events: list[dict]) -> list[dict]:
    """같은 ETF의 캠페인을 하나로 묶는다 — DiD는 상품당 한 번만 돌리면 된다.

    같은 상품을 홈페이지·유튜브·블로그·이벤트에 동시 집행하면 채널 수만큼
    이벤트가 잡히는데, 순매수 시계열은 하나뿐이라 몇 번을 돌려도 처치군은 같다.
    달라지는 건 개입 주차뿐이고, 그건 '가장 먼저 시작한 시점'이 맞다.

    대표 선정: 집행 기간이 명시된 이벤트 > 그 외 최초 감지일.
    묶인 채널 목록은 '멀티채널 집행'의 근거로 남긴다."""
    by_etf: dict[str, list[dict]] = {}
    for e in events:
        by_etf.setdefault(e["ETF"], []).append(e)

    out = []
    for etf, evs in by_etf.items():
        dated = [e for e in evs if e.get("date")]
        board = [e for e in dated if e.get("채널") == "이벤트 보드"]
        # 이벤트 보드가 있으면 그 시작일이 개입 시점 — 추정이 아니라 고지된 값이다
        rep = min(board or dated or evs, key=lambda e: e.get("date") or "9999")
        rep = dict(rep)
        chans = sorted({e["채널"] for e in evs})
        rep["채널목록"] = chans
        rep["채널수"] = len(chans)
        rep["감지건수"] = len(evs)
        if len(chans) > 1:
            rep["근거"] = f'{rep.get("근거", "")} · {len(chans)}개 채널 동시'.strip(" ·")
        # 상품 단위 유형 — 한 채널이라도 이벤트면 그 상품은 판촉 대상이다
        evs_paid = [e for e in evs if e.get("유형") == EVENT]
        rep["유형"] = EVENT if evs_paid else CONTENT
        rep["이벤트채널"] = sorted({e["채널"] for e in evs_paid})
        # 정렬 기준은 '언제 시작했나'가 아니라 '얼마나 밀고 있나'.
        # 날짜로 정렬하면 블로그 글 한 건이 기간 고지된 신규상장 이벤트를 앞선다.
        # (배너는 게시일이 없어 수집일이 붙으므로 날짜 정렬에 특히 취약하다.)
        rep["집행강도"] = (30 if evs_paid else 0) + len(chans) * 10 + min(len(evs), 4)
        out.append(rep)
    out.sort(key=lambda e: (e["집행강도"], e.get("date") or ""), reverse=True)
    return out


def kodex_etfs() -> list[str]:
    return sorted(n for n, _, issuer in ETF_UNIVERSE if issuer == "KODEX")


# ── 대조군 구조 일치 — 처치군과 같은 '종류'의 상품끼리만 비교한다 ─────────────
# 예전엔 상품명 키워드(테마·'레버리지' 등)와 기초지수명에서 수식어를 걷어낸 '기초자산
# 코어'로 판정했다. 키워드 테마가 틀리면 진짜 비교 대상이 후보에도 못 올랐고(KODEX
# 필수소비재가 '신재생·수소'), 레버리지 처치군에 1배 상품이 붙었다(코스닥150레버리지 ←
# 코스닥150 8개, 실측 2026-12-11). 이제 KRX 공식 분류(기초시장·기초자산·추적배수·복제방법)를
# 쓴다. 상품명이 스스로 밝힌 구조(커버드콜·(H)·단일종목)만 이름에서 읽는다.


def _fx_hedged(name: str) -> bool:
    """환헤지형 여부 — 기초지수가 같아도 환율 국면에 따라 자금이 반대로 움직인다
    (원화 약세면 환노출로, 강세면 (H)로 몰린다). 대조군은 같은 쪽만 쓴다."""
    return "(H)" in name


def _covered_call(name: str) -> bool:
    """커버드콜 래퍼 여부 — 기초자산이 같아도 인컴형은 투자자층·자금 동학이 다르다."""
    return "커버드콜" in name


# ── 일별 수익률 상관 — 구성종목 유사성의 관측 가능한 지문 ─────────────────────
# 구성종목(PDF)은 KRX Open API가 제공하지 않아 직접 볼 수 없다. 대신 보유 종목이
# 같으면 가격이 거의 완벽하게 같이 움직인다는 사실을 쓴다(같은 지수 추종끼리
# 일별 수익률 상관 0.99+). 이름에 같은 '반도체'가 있어도 대형주 ETF와 장비
# 소부장 ETF는 상관 0.7~0.8대로 갈라진다(실측 2026-08-08: KODEX 반도체 vs
# SOL 반도체전공정 +0.778, TSMC파운드리밸류체인 +0.727 — 대형주 추종은 0.95+).
CORR_MIN = 0.95        # 자산 테마에서 대조군으로 인정할 최소 일별 수익률 상관
CORR_GUARD = 0.90      # 전략 테마: 지수 일치라도 이 밑이면 공시와 실체가 다른 것
CORR_MIN_OBS = 20      # 상관을 신뢰할 최소 공통 거래일 수
# 상관은 방향만 보고 크기는 안 본다 — 미국 기술주·채권처럼 시장 전체가 같이 움직이는 곳에선
# 성격이 다른 상품도 0.95를 넘는다. 일별 변동 폭(표준편차) 비율이 이 범위 밖이면 다른 상품이다.
# 실측 2026-12-11로 막힌 짝 29건: 만기가 다른 국고채(1.4배), 10종목 집중 vs 나스닥100(0.76배) 등.
VOL_BAND = (0.8, 1.25)
_PRICES_PATH = Path(__file__).parent / "data" / "etf_prices.json"
_price_cache: dict = {}


def _price_returns():
    """{티커: 일별 수익률 ndarray} — etf_prices.json(주간 배치 산출)을 1회 로드."""
    if "rets" not in _price_cache:
        try:
            raw = json.loads(_PRICES_PATH.read_text())
            rets = {}
            for tk, closes in raw.get("closes", {}).items():
                a = np.array([np.nan if v is None else float(v) for v in closes])
                with np.errstate(invalid="ignore", divide="ignore"):
                    rets[tk] = a[1:] / a[:-1] - 1
            _price_cache["rets"] = rets
        except Exception:
            _price_cache["rets"] = {}
    return _price_cache["rets"]


def _name_to_ticker():
    if "tk" not in _price_cache:
        _price_cache["tk"] = {e["종목명"]: e.get("티커", "")
                              for e in load_etf_flows().get("etfs", [])}
    return _price_cache["tk"]


def return_corr(a_name: str, b_name: str) -> tuple[float | None, int]:
    """두 ETF의 일별 수익률 상관과 공통 관측일 수. 데이터 없으면 (None, 0)."""
    rets, tk = _price_returns(), _name_to_ticker()
    ra, rb = rets.get(tk.get(a_name, "")), rets.get(tk.get(b_name, ""))
    if ra is None or rb is None:
        return None, 0
    m = ~(np.isnan(ra) | np.isnan(rb))
    n = int(m.sum())
    if n < CORR_MIN_OBS:
        return None, n
    return float(np.corrcoef(ra[m], rb[m])[0, 1]), n


# ── 구성종목 비중 겹침 — 유사성의 1차 기준 ────────────────────────────────────
# KIS API의 ETF 구성종목시세(국내 자산만 제공)로 실제 보유 종목·비중을 받아
# Σ min(비중A, 비중B)를 잰다. 같은 포트폴리오면 100%에 가깝다.
# 실측 2026-08-08, KODEX 반도체(하이닉스+삼전 60.8%) 기준:
#   TIGER 반도체 92.8% · 반도체TOP10 65.7% · Fn K-반도체 56.9%
#   AI반도체소부장 25.1% · 후공정 13.3% · 전공정 10.7%
# 기준선 70%는 통계가 아니라 정책이다: 잘못된 대조군으로 낸 DiD는 약한 추정이
# 아니라 인과의 탈을 쓴 틀린 숫자이므로, 확실히 같은 자산일 때만 잰다.
# 이 기준을 못 넘는 후보뿐이면 대조군을 비워 두고 DiD를 수행하지 않는다 —
# 억지로 잰 숫자보다 '측정 못 함'이 낫다. 대가도 안다: 65~69%대의 동종
# 대형주 상품(반도체TOP10 66% 등, 집중형이라 겹침 천장이 낮은 것)까지
# 잘리고, 분산형 테마(바이오, 최고 37%)는 대조군이 아예 없다.
# 해외 자산 ETF는 KIS가 구성종목을 주지 않으므로 일별 수익률 상관으로 대신한다.
OVERLAP_MIN = 70.0
_HOLDINGS_PATH = Path(__file__).parent / "data" / "etf_holdings.json"


def _holdings():
    if "hold" not in _price_cache:
        try:
            raw = json.loads(_HOLDINGS_PATH.read_text()).get("holdings", {})
            _price_cache["hold"] = {tk: {c: w for c, _, w in rows}
                                    for tk, rows in raw.items() if rows}
        except Exception:
            _price_cache["hold"] = {}
    return _price_cache["hold"]


def holdings_overlap(a_name: str, b_name: str) -> float | None:
    """공시 구성종목 비중 겹침(%) = Σ min(비중A, 비중B). 한쪽이라도 없으면 None."""
    hold, tk = _holdings(), _name_to_ticker()
    ha, hb = hold.get(tk.get(a_name, "")), hold.get(tk.get(b_name, ""))
    if not ha or not hb:
        return None
    return sum(min(w, ha[c]) for c, w in hb.items() if c in ha)


def vol_ratio(a_name: str, b_name: str) -> float | None:
    """b의 일별 수익률 표준편차 ÷ a의 것. 데이터가 부족하면 None."""
    rets, tk = _price_returns(), _name_to_ticker()
    ra, rb = rets.get(tk.get(a_name, "")), rets.get(tk.get(b_name, ""))
    if ra is None or rb is None:
        return None
    m = ~(np.isnan(ra) | np.isnan(rb))
    if int(m.sum()) < CORR_MIN_OBS:
        return None
    sa, sb = float(np.std(ra[m])), float(np.std(rb[m]))
    return sb / sa if sa > 0 else None


def similar_enough(treat_name: str, cand_name: str) -> tuple[bool, str]:
    """대조군 적합성 — 구성종목 겹침을 먼저 보고, 없으면 수익률 상관으로.
    반환 (적합 여부, 근거 문자열). 어느 쪽으로도 확인 불가면 부적합 —
    검증 못 한 후보로 머릿수를 채우는 것보다 비워 두는 게 낫다.

    겹침 경로에도 상관 CORR_GUARD를 건다: KIS는 국내 보유 종목만 주고 그 비중을 100%로
    환산해, 해외 종목이 대부분인 상품의 겹침이 부풀려진다(실측: ACE 아시아TOP50이
    KODEX MSCI Korea와 74% 겹침, 상관 0.85). 상관 경로에는 변동 폭 비율을 건다."""
    c, n = return_corr(treat_name, cand_name)
    ov = holdings_overlap(treat_name, cand_name)
    if ov is not None:
        if c is not None and c < CORR_GUARD:
            return False, f"겹침 {ov:.0f}%이나 상관 {c:+.2f}"
        return ov >= OVERLAP_MIN, f"겹침 {ov:.0f}%"
    if c is not None:
        if c < CORR_MIN:
            return False, f"상관 {c:+.2f}"
        vr = vol_ratio(treat_name, cand_name)
        if vr is None or not (VOL_BAND[0] <= vr <= VOL_BAND[1]):
            return False, f"상관 {c:+.2f}이나 변동 폭 {vr:.2f}배" if vr else "변동 폭 확인 불가"
        return True, f"상관 {c:+.2f} · 변동 폭 {vr:.2f}배"
    return False, "확인 불가"


def _control_structure(name: str, k: dict) -> tuple:
    """같은 종류인지 — KRX 공식 기초시장·기초자산·추적배수 + 상품명이 밝힌 구조."""
    return (k.get("기초시장분류"), k.get("기초자산분류"), k.get("추적배수"),
            _covered_call(name), _fx_hedged(name), "단일종목" in name)


def _is_active(k: dict) -> bool:
    return "액티브" in (k.get("복제방법") or "")


def _idx_key(idx_name: str) -> str:
    return re.sub(r"\s+", "", idx_name or "").upper()


def control_group(treat_name: str, universe: pd.DataFrame | None = None) -> list[str]:
    """처치군과 같은 종류의 비(非)KODEX 경쟁 ETF — KRX 공식 분류 기준.

    1) 구조 일치: 기초시장분류·기초자산분류·추적배수(공식)와 커버드콜·환헤지·단일종목
       (상품명이 밝힌 구조)이 같아야 한다. 레버리지 처치군에 1배 상품, 국내 금현물에
       해외 금이 붙지 않는다.
    2) 1순위 — 공식 기초지수명이 똑같은 패시브 ETF. 가장 엄격하고 보는 사람이 확인하기
       쉬운 기준이다. 액티브는 벤치마크만 같고 운용은 다를 수 있어 여기서 뺀다(실측:
       TIME 미국S&P500액티브 상관 0.84). 같은 지수라도 실제 움직임이 다르면(상관 <
       CORR_GUARD) 뺀다.
    3) 2순위 — 1순위가 없을 때만, 실제 구성종목 겹침 ≥ OVERLAP_MIN(해외는 수익률 상관 ≥
       CORR_MIN + 변동 폭 VOL_BAND). similar_enough 참고.

    공식 분류 파일에 없는 처치군은 비워 둔다 — 분류를 추측하지 않는다.
    적합한 후보가 적으면 적은 대로 쓴다 — 엉뚱한 대조군으로 머릿수를 채우는 것보다 낫다."""
    if universe is None or not len(universe):
        theme = next((t for n, t, _ in ETF_UNIVERSE if n == treat_name), None)
        return sorted(n for n, t, issuer in ETF_UNIVERSE if t == theme and issuer != "KODEX")
    kt = krx_class(treat_name)
    if not kt:
        return []
    st = _control_structure(treat_name, kt)
    pool = []
    for c in universe.loc[(universe["운용사"] != "KODEX")
                          & (universe["종목명"] != treat_name), "종목명"].unique():
        kc = krx_class(c)
        if kc and _control_structure(c, kc) == st:
            pool.append((c, kc))
    if not _is_active(kt):
        same_idx = []
        for c, kc in pool:
            if _is_active(kc) or _idx_key(kc.get("기초지수명")) != _idx_key(kt.get("기초지수명")):
                continue
            corr, _n = return_corr(treat_name, c)
            if corr is not None and corr < CORR_GUARD:
                continue
            same_idx.append(c)
        if same_idx:
            return sorted(same_idx)
    return sorted(c for c, _ in pool if similar_enough(treat_name, c)[0])


def event_study(df: pd.DataFrame, treat: str, controls: list[str], event_week: str,
                pre: int = BASELINE_WEEKS, weights: dict[str, float] | None = None) -> pd.DataFrame:
    """집행 전 pre주를 '고정' 기준선으로 삼은 주차별 DiD (사건연구).

    did_series의 롤링 기준선과 다르다. 롤링은 각 주가 자기 직전 13주를 기준으로 삼아
      ① 이벤트 전 구간이 0 근처로 모이지 않아 평행추세를 눈으로 확인할 수 없고
      ② 집행 후로 갈수록 기준선에 집행 기간이 섞여 효과가 스스로 희석된다
        (실측 2026-08-08 미국S&P500 7월 2주: 롤링 +2.12%p vs 고정 +1.71%p).
    고정 기준선이면 모든 주가 같은 '평소'와 비교되므로, 이벤트 전 막대가 0 근처인지로
    평행추세가 그림으로 검증되고 집행 후 막대는 효과의 시간 경로가 된다.
    ※ 집행 주 값은 두 방식이 같다 — 그 주의 '직전 13주'가 곧 '집행 전 13주'다.

    반환: 주차 · 상대주차(집행=0) · DiD · 구간('전'/'후'). 표시 구간은 -pre부터.
    """
    d = _smoothed_intensity(df)
    weeks = [w for w in dict.fromkeys(d["주차"]) if isinstance(w, str)]
    if event_week not in weeks:
        return pd.DataFrame()
    ei = weeks.index(event_week)
    lo = max(0, ei - pre)
    if lo == ei:                       # 집행 전 구간이 없으면 기준선을 못 만든다
        return pd.DataFrame()

    def strength(name):
        return d[d["종목명"] == name].set_index("주차")["강도"].reindex(weeks)

    t = strength(treat)
    base_t = t.iloc[lo:ei].mean()
    base_c = {c: strength(c).iloc[lo:ei].mean() for c in controls}
    rows = []
    for i in range(lo, len(weeks)):
        dt = t.iloc[i] - base_t
        vals, ws = [], []
        for c in controls:
            v = strength(c).iloc[i] - base_c[c]
            if pd.notna(v) and pd.notna(base_c[c]):
                vals.append(v)
                ws.append(max(float((weights or {}).get(c, 1.0)), 0.0))
        if pd.isna(dt) or not vals:
            continue
        dc = (float(np.average(vals, weights=ws)) if sum(ws) > 0
              else float(np.mean(vals)))
        rows.append({"주차": weeks[i], "상대주차": i - ei,
                     "Δ처치": float(dt), "Δ대조군": float(dc),
                     "DiD": float(dt - dc), "구간": "전" if i < ei else "후"})
    return pd.DataFrame(rows)


def did_latest(df: pd.DataFrame, treat: str, controls: list[str], event_week: str,
               end_week: str | None = None, weights: dict[str, float] | None = None,
               week_order: list[str] | None = None) -> dict:
    """집행 기간 전체의 평균 DiD와 점수. 기준선은 집행 전 13주 고정.

    한 주 값으로는 판정할 수 없다. 같은 이벤트가 주차마다 0점에서 100점까지
    오간다(실측 미국S&P500 10주: 61·25·93·0·2·100·60·89·68·29). 첫 주를 고르든
    최신 주를 고르든 그 주의 우연이 결론이 된다.

    집행 기간 평균은 노이즈가 √n으로 줄어든다. 그래서 점수는 평균을 표준오차
    (평소 변동폭 ÷ √집행주수)로 나눠 매긴다. 집행 1주차면 평균 = 그 주 값이라
    자연히 같아진다.

    기준선이 고정이라 집행 주차가 늘어도 같은 '평소'와 비교된다.
    ③과 ④가 같은 값을 말하도록 계산은 여기 한 곳에만 둔다.
    반환: available·did(집행 평균)·score·z·delta_*(평균)·base_std·n_hist에
    측정 마지막 주(week)·집행 주수(n_run)·최신 주 값(did_last)을 더한다.
    """
    es = event_study(df, treat, controls, event_week, weights=weights)
    if not len(es):
        return {"available": False, "fallback": "집행 전 구간이 없어 기준선을 만들 수 없습니다"}
    pre = es[es["구간"] == "전"]["DiD"].dropna()
    post = es[es["구간"] == "후"]
    if not len(post):
        return {"available": False, "fallback": "집행 이후 주가 아직 없습니다"}

    order = week_order or list(dict.fromkeys(df["주차"]))
    if end_week and end_week in order:
        # 종료된 이벤트는 마지막 집행 주까지만 본다 — 끝난 뒤 주는 효과가 아니다
        keep = post[post["주차"].apply(
            lambda w: w in order and order.index(w) <= order.index(end_week))]
        post = keep if len(keep) else post
    r = post.iloc[-1]
    n_run = len(post)
    out = {"available": True, "week": r["주차"], "n_run": n_run,
           "delta_treat": float(post["Δ처치"].mean()),
           "delta_ctrl": float(post["Δ대조군"].mean()),
           "did": float(post["DiD"].mean()), "did_last": float(r["DiD"]),
           "week_last": r["주차"], "n_pos": int((post["DiD"] > 0).sum()),
           "score": None, "z": None, "fallback": None}
    if len(pre) < ZSCORE_MIN_HIST or float(pre.std()) < 1e-9:
        out["fallback"] = (f"집행 전 DiD {len(pre)}주 — 점수 산출에 부족"
                           f"(최소 {ZSCORE_MIN_HIST}주), DiD 원값만 제공")
        return out
    sd = float(pre.std())
    se = sd / math.sqrt(n_run)          # 평균의 표준오차 — 주수가 늘수록 잣대가 좁아진다
    z = (out["did"] - float(pre.mean())) / se
    out.update(z=round(float(z), 2), score=round(100 / (1 + math.exp(-z)), 1),
               base_mean=round(float(pre.mean()), 2),
               base_std=round(sd, 2), std_err=round(se, 2), n_hist=int(len(pre)))
    return out


def _smoothed_intensity(df: pd.DataFrame) -> pd.DataFrame:
    """매수강도(스무딩) = 순매수액 / (전주 순자산 + α) × 100."""
    d = df.copy()
    d["전주순자산"] = _prev_aum(d)
    d["강도"] = d["순매수액"] / (d["전주순자산"] + LAPLACE_ALPHA) * 100
    return d


# 평행추세 판정 기준 — 개입 이전 구간에서 처치군과 얼마나 같이 움직였나
PARALLEL_MIN_WEEKS = 4    # 이보다 짧으면 검증 자체가 불가
PARALLEL_GOOD = 0.30      # 개별 후보 Δ상관 — 이제는 참고 지표로만 표시한다

# 평행추세 판정 — 개별 후보의 상관이 아니라 '합산 대조군 대비 사전 추세'로 본다.
#
# 왜 바꿨나: 순유입(설정·환매)은 종목 간 상관이 원래 낮다. 가격은 같이 움직여도
# 자금 유입은 각 ETF의 LP·기관 사정에 따라 따로 일어나는 lumpy 이벤트라서다.
# 실측(2026-08-08): 개별 후보 상관 평균 +0.048, 음수 46%. 관측을 12→40주로
# 늘려도 개선되지 않고 오히려 0으로 수렴했다 — 짧은 구간의 높은 상관이 노이즈였다.
# 상관 0.30 기준은 가격 시계열용이지 자금 흐름용이 아니다.
#
# 대신 DiD의 평행추세 가정을 직접 확인한다: 개입 이전 구간의 DiD가 0 근처에서
# 안정적이면 두 집단은 같이 움직여온 것이다. DiD가 실제로 쓰는 합산(순자산 가중)
# 대조군에 대해 재므로 검증과 계산의 대상이 일치한다.
#   비율 = |개입 전 DiD 평균| ÷ 개입 전 DiD 표준편차
PRETREND_MAX = 0.30       # 이 이하면 평행추세 성립으로 본다
PRETREND_MIN_WEEKS = 5    # 개입 전 DiD가 이보다 적으면 판정 불가


def control_diagnostics(df: pd.DataFrame, treat: str, candidates: list[str],
                        event_week: str) -> pd.DataFrame:
    """후보별 평행추세 적합도 — DiD가 성립하는지 실제로 확인한다.

    DiD의 가정은 '마케팅이 없었다면 처치군도 대조군과 같은 방향으로 움직였을 것'이다.
    테마·기초시장이 같다는 건 그럴듯한 이유일 뿐 검증이 아니다. 개입 이전 구간에서
    주간 변화량(Δ)이 실제로 동행했는지를 본다.

    반환 컬럼: 종목명·공통주·상관·평행오차·순자산·판정
      상관   = 개입 전 Δ강도의 상관계수 (음수면 반대로 움직임 = 부적합)
      평행오차 = |Δ처치 − Δ대조|의 평균. 작을수록 나란히 움직였다는 뜻
    """
    d = _smoothed_intensity(df)
    weeks = list(dict.fromkeys(d["주차"]))
    if event_week not in weeks:
        return pd.DataFrame()
    pre = weeks[: weeks.index(event_week)]
    aum = df.drop_duplicates("종목명").set_index("종목명")["순자산"]

    def series(n):
        return d[d["종목명"] == n].set_index("주차")["강도"].reindex(weeks)

    t = series(treat).loc[pre].astype(float)
    rows = []
    for c in candidates:
        b = series(c).loc[pre].astype(float)
        m = t.notna() & b.notna()
        n_pre = int(m.sum())
        corr = np.nan
        err = np.nan
        if n_pre >= 2:
            dt_, dc_ = t[m].diff(), b[m].diff()
            err = float(np.nanmean(np.abs(dt_ - dc_)))
            # 처치군이 개입 전 내내 0이면(신규상장) 분산이 없어 상관을 낼 수 없다
            if t[m].std() > 0 and b[m].std() > 0:
                corr = float(np.corrcoef(t[m], b[m])[0, 1])
        # 검증 불가는 원인이 두 가지다 — 관측이 짧은 것과, 값이 아예 안 움직인 것.
        # 둘을 뭉치면 "7주인데 최소 4주 필요"처럼 앞뒤가 안 맞는 안내가 나간다.
        reason = ""
        if n_pre < PARALLEL_MIN_WEEKS:
            verdict, reason = "검증 불가", f"집행 이전 관측 {n_pre}주 (최소 {PARALLEL_MIN_WEEKS}주 필요)"
        elif np.isnan(corr):
            if n_pre >= 2 and float(t[m].std() or 0) == 0:
                verdict, reason = "검증 불가", "처치군이 집행 이전 내내 순매수 0 (신규 상장) — 변화가 없어 상관 계산 불가"
            elif n_pre >= 2 and float(b[m].std() or 0) == 0:
                verdict, reason = "검증 불가", "대조군 후보가 집행 이전 내내 순매수 0"
            else:
                verdict, reason = "검증 불가", "상관 계산 불가"
        elif corr < 0:
            verdict = "부적합"
        elif corr < PARALLEL_GOOD:
            verdict = "약함"
        else:
            verdict = "양호"
        rows.append({"종목명": c, "공통주": n_pre, "상관": corr,
                     "평행오차": err, "순자산": float(aum.get(c, 0) or 0),
                     "판정": verdict, "사유": reason})
    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["판정", "상관"], ascending=[True, False],
                              key=lambda s: s.map({"양호": 0, "약함": 1, "검증 불가": 2,
                                                   "부적합": 3}) if s.name == "판정" else s)
    return out.reset_index(drop=True)


def select_controls(diag: pd.DataFrame, max_n: int | None = None) -> list[str]:
    """대조군 채택 — control_group이 추린 적합 후보를 순자산 큰 순으로 전부 쓴다.

    개수 상한을 두지 않는다. 적합성은 control_group(기초자산·채권혼합 일치)이
    이미 걸렀으므로, 적합한 후보가 많으면 많을수록 합산 평균이 안정되고 적으면
    적은 대로 쓴다 — 상한 5로 자르던 시절에는 순자산 순위에 밀려 기초자산이
    같은 후보가 탈락하고 엉뚱한 대형 종목이 들어왔다(실측 2026-08-08).
    소형 종목의 lumpy한 설정·환매는 순자산 가중평균이 눌러준다.

    예전에 쓰던 개별 후보 Δ상관 필터는 폐기했다 — 순유입은 종목 간 상관이 원래
    낮아 그 기준으로는 대부분이 탈락했다(실측: 후보의 46%가 음의 상관). 평행추세는
    합산 대조군에 대해 pretrend_check로 검증한다."""
    if diag is None or not len(diag):
        return []
    d = diag.copy()
    if "순자산" in d.columns:
        d = d.sort_values("순자산", ascending=False)
    names = d["종목명"].tolist()
    return names[:max_n] if max_n else names


def did_series(df: pd.DataFrame, treat: str, controls: list[str],
               weights: dict[str, float] | None = None) -> pd.DataFrame:
    """주차별 DiD 시계열: Δ처치(13주 베이스라인 대비) − Δ대조군 평균."""
    d = _smoothed_intensity(df)
    weeks = list(dict.fromkeys(d["주차"]))

    def intensity_of(name: str) -> pd.Series:
        s = d[d["종목명"] == name].set_index("주차")["강도"]
        return s.reindex(weeks)

    treat_s = intensity_of(treat)
    ctrl_df = pd.DataFrame({c: intensity_of(c) for c in controls}) if controls else pd.DataFrame(index=weeks)

    rows = []
    for i, wk in enumerate(weeks):
        if i < 1:
            continue
        lo = max(0, i - BASELINE_WEEKS)
        base_t = treat_s.iloc[lo:i].mean()
        delta_t = treat_s.iloc[i] - base_t
        if len(controls):
            pairs = [(c, ctrl_df[c].iloc[i] - ctrl_df[c].iloc[lo:i].mean()) for c in controls]
            valid = [(c, v) for c, v in pairs if pd.notna(v)]
            if valid:
                # 단순 평균은 96억 ETF와 1,782억 ETF를 같은 비중으로 다뤄
                # 소형 종목의 노이즈가 그대로 들어온다 → 순자산 가중이 기본
                ws = [max(float((weights or {}).get(c, 1.0)), 0.0) for c, _ in valid]
                tot = sum(ws)
                delta_c = (float(np.average([v for _, v in valid], weights=ws))
                           if tot > 0 else float(np.mean([v for _, v in valid])))
            else:
                delta_c = np.nan
        else:
            delta_c = np.nan
        did = delta_t - delta_c if not math.isnan(delta_c) else np.nan
        rows.append(
            {"주차": wk, "처치강도": treat_s.iloc[i], "Δ처치": delta_t, "Δ대조군": delta_c, "DiD": did}
        )
    return pd.DataFrame(rows)


def pretrend_check(series: pd.DataFrame, week: str) -> dict:
    """개입 이전 DiD가 0 근처에서 안정적인가 — 평행추세 직접 검증.

    반환: {가능, 주수, 평균, 표준편차, 비율, 판정, 사유}
    판정: 양호(≤기준) / 약함(≤2배) / 부적합(그 이상) / 검증 불가(관측 부족)
    """
    hit = series.index[series["주차"] == week]
    pre = series[series.index < hit[0]] if len(hit) else series
    vals = pre["DiD"].dropna()
    out = {"가능": False, "주수": int(len(vals)), "평균": None,
           "표준편차": None, "비율": None, "판정": "검증 불가", "사유": ""}
    if len(vals) < PRETREND_MIN_WEEKS:
        out["사유"] = f"집행 이전 DiD {len(vals)}주 (최소 {PRETREND_MIN_WEEKS}주 필요)"
        return out
    m, sd = float(vals.mean()), float(vals.std())
    if sd <= 1e-9:
        out["사유"] = "집행 이전 DiD가 전혀 움직이지 않음 — 판정 불가"
        return out
    ratio = abs(m) / sd
    out.update(가능=True, 평균=round(m, 2), 표준편차=round(sd, 2), 비율=round(ratio, 2))
    if ratio <= PRETREND_MAX:
        out["판정"] = "양호"
    elif ratio <= PRETREND_MAX * 2:
        out["판정"] = "약함"
        out["사유"] = f"집행 전에도 대조군과 평균 {m:+.2f}%p 벌어져 있었다"
    else:
        out["판정"] = "부적합"
        out["사유"] = (f"집행 전부터 대조군보다 평균 {m:+.2f}%p 앞서 있어 "
                      f"효과와 추세를 구분할 수 없다")
    return out


MIN_BASELINE_ACTIVE = 4   # 개입 이전에 실제 거래가 있었던 최소 주 수


def pre_history_weeks(df: pd.DataFrame, treat: str, week: str) -> int:
    """이벤트 주 이전에 처치 ETF의 자금 흐름이 실제로 있었던 주 수.

    did_score의 베이스라인 가드와 같은 셈이다. ③ 탭이 이 값을 미리 봐서, 상장 직후라
    측정할 수 없는 이벤트를 '분석 가능'으로 띄우고 빈 대조군 칸을 보여 주지 않게 한다
    (실측 2026-12-29: 12/22 상장 KODEX 코스닥150커버드콜액티브 — 이력 0주, 대조군 0개)."""
    s = did_series(df, treat, [])
    row = s[s["주차"] == week]
    if row.empty:
        return 0
    prior = s[s.index < row.index[0]]["처치강도"]
    return int((prior.fillna(0) != 0).sum())


def did_score(series: pd.DataFrame, week: str) -> dict:
    """해당 주차 DiD를 Z-score 표준화 후 Sigmoid로 0~100점 변환."""
    row = series[series["주차"] == week]
    if row.empty:
        return {"available": False}

    # 베이스라인 가드 — 개입 이전 기간에 거래 자체가 없었다면 DiD는 성립하지 않는다.
    # (상장 전 순매수는 0이므로 베이스라인이 0이 되고, 상장 첫 주 유입이
    #  통째로 '효과'로 계산돼 수백 %p 같은 허수가 나온다 — 실측 확인)
    # 사유는 둘이다: 상품이 그때 없었거나(신규 상장), 수집 구간이 개입보다
    # 늦게 시작했거나. 화면이 둘을 구분해 말할 수 있게 숫자를 실어 보낸다 —
    # 예전에는 무조건 '신규 상장 등으로'라고 적어, 12주 창 맨 앞에 걸린
    # 기존 상품까지 신규 상장으로 설명했다(실측 2026-08-08: 미국S&P500·나스닥100).
    prior = series[series.index < row.index[0]]["처치강도"]
    active = int((prior.fillna(0) != 0).sum())
    if active < MIN_BASELINE_ACTIVE:
        return {
            "available": True, "did": None, "score": None, "z": None,
            "delta_treat": None, "delta_ctrl": None,
            "pre_weeks": active, "pre_need": MIN_BASELINE_ACTIVE,
            "fallback": f"이벤트 집행 전 이력 {active}주 — 베이스라인이 부족해 DiD "
                        f"측정 불가 (필요 {MIN_BASELINE_ACTIVE}주)",
        }
    r = row.iloc[0]
    # '평소'는 이벤트 집행 이전 구간만 쓴다. 예전에는 이벤트 주 하나만 빼고 전부
    # 썼는데, 장기 이벤트에서는 집행 중인 주가 '평소'로 들어가 기준선을 효과 쪽으로
    # 끌어올려 자기 효과를 지웠다(실측 2026-08-08: 미국S&P500은 평소 15주 중 9주가
    # 집행 기간이었다 — 이벤트가 6월 1주~12월 31일로 213일짜리다).
    # ※ 한계: 자금 흐름의 변동성은 시기마다 다르다(실측: 종목 간 산포가 주별로
    #   최대 7.2배, DiD 자체의 σ도 전·후반 1.6~1.7배 차이). 과거 구간의 σ로 이벤트
    #   주를 재므로 국면이 바뀌면 z가 부풀거나 묻힐 수 있다. 방향은 예측되지 않는다.
    #   이벤트 후 주를 섞는 편향(효과를 지우는 쪽)보다는 낫다고 보고 이 방식을 쓴다.
    _pre = series.iloc[:series.index.get_loc(row.index[0])]
    hist = _pre["DiD"].dropna().tail(ZSCORE_WINDOW)
    result = {
        "available": True,
        "delta_treat": float(r["Δ처치"]) if pd.notna(r["Δ처치"]) else None,
        "delta_ctrl": float(r["Δ대조군"]) if pd.notna(r["Δ대조군"]) else None,
        "did": float(r["DiD"]) if pd.notna(r["DiD"]) else None,
        "score": None,
        "z": None,
        "fallback": None,
    }
    if result["did"] is None:
        result["fallback"] = "대조군 없음 — Δ처치군(시장효과 미제거)만 제공"
        return result
    if len(hist) >= ZSCORE_MIN_HIST and hist.std() > 1e-9:
        z = (result["did"] - hist.mean()) / hist.std()
        result["z"] = round(float(z), 2)
        result["score"] = round(100 / (1 + math.exp(-z)), 1)
        # 해석용 기준값 — '평소'가 실제로 몇 %p인지 보여주기 위해 함께 반환
        result["base_mean"] = round(float(hist.mean()), 2)
        result["base_std"] = round(float(hist.std()), 2)
        result["n_hist"] = int(len(hist))
    else:
        result["fallback"] = (f"이력 {len(hist)}주 — 점수 산출에 부족"
                              f"(최소 {ZSCORE_MIN_HIST}주), DiD 원값만 제공")
    return result


# ══════════════════════════════════════════════
# 데이터 기반 인사이트 엔진 (규칙 기반 — LLM 연동 시 교체 지점)
# 특정 전략 프레임 없이 수집 데이터의 신호만으로 도출
# ══════════════════════════════════════════════
def build_insights(theme_tbl: pd.DataFrame, keywords: list[dict],
                   did_board: pd.DataFrame, youtube: dict) -> dict:
    """수집 데이터를 종합해 요약·시그널·채널평가·액션을 생성."""
    tt = theme_tbl.copy()
    tt["점수"] = tt["수익률"] + tt["모멘텀"]
    rising = tt.sort_values("점수", ascending=False)
    falling = tt.sort_values("점수")
    top_theme, low_theme = rising.iloc[0], falling.iloc[0]

    kw_rise = [k for k in keywords if k["증감"] > 10]
    kw_fall = [k for k in keywords if k["증감"] < -10]

    # 유튜브 채널 활동 요약
    yt_stats = []
    for b, vids in youtube.items():
        if vids:
            yt_stats.append({"brand": b, "n": len(vids), "views": sum(v["views"] for v in vids),
                             "top": max(vids, key=lambda v: v["views"])})
    yt_stats.sort(key=lambda x: -x["views"])

    best = did_board.dropna(subset=["score"]).sort_values("score", ascending=False) if len(did_board) else did_board
    top_did = best.iloc[0] if len(best) else None
    low_did = best.iloc[-1] if len(best) > 1 else None

    summary = [
        f"{top_theme['테마']} 테마가 금주 {top_theme['수익률']:+.1f}% (전주 대비 {top_theme['모멘텀']:+.1f}%p 가속)로 시장을 주도",
        (f"KODEX 마케팅 효과 최고점은 {top_did['종목명']} — DiD {top_did['score']:.0f}점"
         if top_did is not None else "금주 DiD 점수 산출 대상 없음 (데이터 확인 필요)"),
        (f"뉴스 키워드 중 '{kw_rise[0]['키워드']}' 언급 {kw_rise[0]['증감']:+d}% 급증"
         if kw_rise else "급등 키워드 없음 — 시장 관심 정체 구간"),
    ]

    signals = [
        {"type": "라이징", "text": f"{r.테마}: 금주 {r.수익률:+.1f}% (전주 대비 {r.모멘텀:+.1f}%p) · 순매수 {r.순매수합:+,.0f}억"}
        for r in rising.head(3).itertuples()
    ] + [
        {"type": "하락", "text": f"{low_theme['테마']}: 금주 {low_theme['수익률']:+.1f}% (전주 대비 {low_theme['모멘텀']:+.1f}%p) — 노출 축소 검토"}
    ]

    channel_eval = [
        f"유튜브 최다 조회 채널: {yt_stats[0]['brand']} (최근 영상 {yt_stats[0]['n']}개 합산 {yt_stats[0]['views']:,}회)" if yt_stats else "유튜브 수집 실패 — 네트워크 확인",
        (f"조회수 1위 영상: [{yt_stats[0]['top']['brand']}] {yt_stats[0]['top']['title'][:40]} ({yt_stats[0]['top']['views']:,}회)"
         if yt_stats else ""),
        f"뉴스 키워드 라이징 {len(kw_rise)}건 / 하락 {len(kw_fall)}건",
    ]

    actions = []
    # 1) 라이징 테마 × KODEX 보유 → 푸시
    kodex_in_top = [n for n, t, iss in ETF_UNIVERSE if iss == "KODEX" and t == top_theme["테마"]]
    if kodex_in_top:
        actions.append({
            "priority": "HIGH", "title": f"{top_theme['테마']} 테마 푸시 — {kodex_in_top[0]}",
            "why": f"테마 수익률 금주 {top_theme['수익률']:+.1f}%, 전주 대비 {top_theme['모멘텀']:+.1f}%p 가속, 순매수 유입 확인",
            "how": "차주 콘텐츠·배너 1순위 배정, 유튜브 신규 영상 소재로 활용",
        })
    # 2) DiD 고득점 → 캠페인 강화
    if top_did is not None and top_did["score"] and top_did["score"] >= 60:
        actions.append({
            "priority": "HIGH", "title": f"{top_did['종목명']} 캠페인 연장·확대",
            "why": f"DiD {top_did['score']:.0f}점 — 시장효과 제거 후에도 순매수 순증 확인",
            "how": "동일 소재로 집행 기간 연장, 유사 테마 ETF로 소재 확장 테스트",
        })
    # 3) DiD 저득점 → 재배분
    if low_did is not None and low_did["score"] is not None and low_did["score"] < 40:
        actions.append({
            "priority": "MID", "title": f"{low_did['종목명']} 마케팅 예산 재배분",
            "why": f"DiD {low_did['score']:.0f}점 — 마케팅 대비 순매수 반응 미약",
            "how": "소재·타깃 교체 후 2주 재측정, 무반응 지속 시 라이징 테마로 예산 이동",
        })
    # 4) 라이징 키워드 콘텐츠
    if kw_rise:
        actions.append({
            "priority": "MID", "title": f"'{kw_rise[0]['키워드']}' 키워드 콘텐츠 선점",
            "why": f"언급량 {kw_rise[0]['증감']:+d}% 급증 — 검색 유입 선점 기회",
            "how": "숏폼 1건 + 블로그 해설 1건 발행, 데이터랩 검색량 반응 추적",
        })
    # 5) 경쟁사 활동 대응
    if yt_stats and yt_stats[0]["brand"] != "KODEX":
        actions.append({
            "priority": "LOW", "title": f"{yt_stats[0]['brand']} 콘텐츠 벤치마킹",
            "why": f"경쟁 채널이 조회수 우위 ({yt_stats[0]['views']:,}회) — 소재·포맷 분석 필요",
            "how": "상위 영상 포맷 분석 후 KODEX 채널 A/B 테스트",
        })

    return {"summary": summary, "signals": signals, "channel_eval": [c for c in channel_eval if c], "actions": actions[:5]}


# ══════════════════════════════════════════════
# 금주 시장 요약 — 주간 등락률 (실시간 호가 스트립 대체)
# 주간 의사결정 도구에 맞춰 최근 5거래일 등락률을 제공한다.
# ══════════════════════════════════════════════
WEEKLY_SOURCES = [
    ("코스피", "domestic", "KOSPI"),
    ("코스닥", "domestic", "KOSDAQ"),
    ("S&P 500", "world", ".INX"),
    ("나스닥", "world", ".IXIC"),
    ("USD/KRW", "fx", "FX_USDKRW"),
]

WEEKLY_FALLBACK = [
    {"name": "코스피", "level": "7,475.94", "daily": 0.4, "weekly": 1.8},
    {"name": "코스닥", "level": "831.23", "daily": -0.2, "weekly": -0.6},
    {"name": "S&P 500", "level": "7,537.43", "daily": 0.2, "weekly": 0.9},
    {"name": "나스닥", "level": "26,121.16", "daily": 0.3, "weekly": 1.4},
    {"name": "USD/KRW", "level": "1,522.40", "daily": 0.1, "weekly": 0.3},
]


def _parse_price(s: str) -> float:
    return float(str(s).replace(",", ""))


def _naver_series(kind: str, code: str, upto: str | None = None, pages: int = 4) -> list[tuple[str, float]]:
    """네이버 시세 [(YYYY-MM-DD, 종가)] 최신순. upto(ISO)를 주면 그날까지를 그 이전으로
    페이지를 넘겨 가며 모은다 — 과거 주차 보기에서 그 주의 지수·환율을 낸다."""
    headers = {"User-Agent": "Mozilla/5.0"}
    out: list[tuple[str, float]] = []
    size = 60 if upto else 10
    for page in range(1, (pages if upto else 1) + 1):
        if kind == "domestic":
            rows = requests.get(f"https://m.stock.naver.com/api/index/{code}/price?pageSize={size}&page={page}",
                                headers=headers, timeout=5).json()
        elif kind == "world":
            rows = requests.get(f"https://api.stock.naver.com/index/{code}/price?pageSize={size}&page={page}",
                                headers=headers, timeout=5).json()
        else:  # fx
            # pageSize는 10 이상이어야 한다 — 7로 보내면 'too_small' 오류 JSON이 오고
            # result가 없어 KeyError로 폴백값이 떴다(실측 2026-10: 화면 1,522.40 · 실제 1,326.50).
            d = requests.get("https://m.stock.naver.com/front-api/marketIndex/prices"
                             f"?category=exchange&reutersCode={code}&page={page}&pageSize={size}",
                             headers=headers, timeout=5).json()
            if "result" not in d:
                raise ValueError(f"환율 응답 오류: {d.get('detailCode') or d.get('message', '')[:80]}")
            rows = d["result"]
        if not rows:
            break
        out += [(str(r.get("localTradedAt", ""))[:10], _parse_price(r["closePrice"])) for r in rows]
        if not upto or out[-1][0] <= (dt.date.fromisoformat(upto) - dt.timedelta(days=14)).isoformat():
            break
    out.sort(reverse=True)
    return [x for x in out if not upto or x[0] <= upto]


def _fetch_weekly_one(label: str, kind: str, code: str, upto: str | None = None) -> dict:
    closes = [v for _, v in _naver_series(kind, code, upto)]
    if len(closes) < 6:
        raise ValueError("이력 부족")
    # 같은 응답(7일치 종가)에서 일간·주간을 함께 계산 — 추가 호출이 없다
    daily = (closes[0] / closes[1] - 1) * 100   # 전일 대비
    weekly = (closes[0] / closes[5] - 1) * 100  # 최근 5거래일
    return {"name": label, "level": f"{closes[0]:,.2f}",
            "daily": round(daily, 2), "weekly": round(weekly, 2)}


def fetch_index_week(code: str, start: str, end: str) -> float | None:
    """지수의 주간 수익률(%) — 주 시작일 직전 거래일 종가 → 주 마지막 거래일 종가.

    fetch_weekly_market의 주간은 '오늘부터 5거래일'이라 리포트 주와 어긋난다.
    섹터 보드와 같은 금→금 구간이 되도록 날짜로 고른다. code = KOSPI | KOSDAQ.
    """
    px = sorted(_naver_series("domestic", code, end))
    last = [v for d, v in px if d <= end]
    prev = [v for d, v in px if d < start]
    if not last or not prev:
        return None
    return round((last[-1] / prev[-1] - 1) * 100, 2)


def fetch_weekly_market(upto: str | None = None) -> list[dict]:
    """주요 지수·환율의 전일 대비·주간 등락률. 실패 항목은 폴백. upto = 과거 주차 기준일."""
    fallback = {f["name"]: f for f in WEEKLY_FALLBACK}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=len(WEEKLY_SOURCES)) as ex:
        futures = {ex.submit(_fetch_weekly_one, *src, upto): src[0] for src in WEEKLY_SOURCES}
        for fut, label in futures.items():
            try:
                results[label] = fut.result()
            except Exception as e:
                # 폴백값은 실시간처럼 보이면 안 된다 — 화면이 '조회 실패'로 그리도록 표시한다
                results[label] = {**fallback[label], "stale": True,
                                  "error": f"{type(e).__name__}: {e}"[:120]}
    return [results[label] for label, _, _ in WEEKLY_SOURCES]


# ══════════════════════════════════════════════
# 테마 검색량 트렌드 — 네이버 데이터랩 (수요 측 지표)
# 뉴스 언급량(공급 측)과 결합해 관심의 성격을 판독한다.
# ══════════════════════════════════════════════
THEME_SEARCH_GROUPS = [
    ("AI반도체", ["AI반도체", "반도체 ETF"]),
    ("금리 인하", ["금리인하", "채권 ETF"]),
    ("K-방산", ["방산주", "방산 ETF"]),
    ("월배당", ["월배당 ETF", "배당 ETF"]),
    ("조선", ["조선주", "조선 ETF"]),
    ("2차전지", ["2차전지", "2차전지 ETF"]),
    ("금 투자", ["금투자", "금 ETF"]),
    ("커버드콜", ["커버드콜", "커버드콜 ETF"]),
    ("원자력", ["원전주", "원자력 ETF"]),
    ("미국주식", ["미국주식", "나스닥"]),
    ("ETF 상장폐지", ["ETF 상장폐지", "ETF 상폐"]),
]

# 데모용 주간 검색량 증감률(%) — 실데이터 연동 시 데이터랩 계산값으로 대체
_DEMO_SEARCH_DELTA = {
    "AI반도체": 34.2, "금리 인하": 12.7, "K-방산": 27.9, "월배당": 4.1,
    "조선": 41.5, "2차전지": -18.3, "금 투자": 22.4, "커버드콜": -9.8,
    "원자력": 8.0, "미국주식": 5.5, "ETF 상장폐지": 15.0,
}


def fetch_theme_search(client_id: str | None = None, client_secret: str | None = None,
                       asof: dt.date | None = None) -> tuple[dict, bool]:
    """테마 키워드별 주간 검색량 증감률(%). 반환: ({키워드: 증감}, 실데이터 여부)."""
    cid = client_id or os.environ.get("NAVER_CLIENT_ID")
    csec = client_secret or os.environ.get("NAVER_CLIENT_SECRET")
    if not (cid and csec):
        return dict(_DEMO_SEARCH_DELTA), False
    try:
        today = asof or dt.date.today()      # 과거 주차 보기면 그 주 기준
        # 부분 주 오염 방지: 진행 중인 주를 제외하고 지난 일요일까지만 조회
        end = today - dt.timedelta(days=today.weekday() + 1)
        start = end - dt.timedelta(weeks=8)
        deltas: dict[str, float] = {}
        # 데이터랩은 요청당 5개 그룹 제한 → 나눠서 호출
        for chunk_start in range(0, len(THEME_SEARCH_GROUPS), 5):
            chunk = THEME_SEARCH_GROUPS[chunk_start : chunk_start + 5]
            body = {
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "timeUnit": "week",
                "keywordGroups": [{"groupName": g, "keywords": kws} for g, kws in chunk],
            }
            r = requests.post(
                "https://openapi.naver.com/v1/datalab/search",
                json=body,
                headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": csec},
                timeout=6,
            )
            r.raise_for_status()
            for res in r.json()["results"]:
                pts = res["data"]
                if len(pts) >= 2 and pts[-2]["ratio"] > 0:
                    deltas[res["title"]] = round(
                        (pts[-1]["ratio"] / pts[-2]["ratio"] - 1) * 100, 1
                    )
        return deltas, True
    except Exception:
        return dict(_DEMO_SEARCH_DELTA), False


def _read_signal(search_delta: float, news_delta: int) -> str:
    """검색량(수요) × 뉴스(공급) 조합 판독."""
    s_up, n_up = search_delta >= 10, news_delta >= 10
    s_dn, n_dn = search_delta <= -10, news_delta <= -10
    if s_up and n_up:
        return "대중 확산"
    if s_up and not n_up:
        return "커뮤니티발 선행"
    if n_up and not s_up:
        return "업계 이슈"
    if s_dn and n_dn:
        return "관심 냉각"
    return "유지"


def theme_trend_table(client_id: str | None = None, client_secret: str | None = None) -> tuple[pd.DataFrame, bool]:
    """테마별 검색량 증감 + 뉴스 언급 + 판독 결합 테이블."""
    search, live = fetch_theme_search(client_id, client_secret)
    rows = []
    for kw in NEWS_KEYWORDS:
        name = kw["키워드"]
        s_delta = search.get(name)
        if s_delta is None:
            continue
        rows.append(
            {
                "키워드": name,
                "검색증감": s_delta,
                "뉴스언급": kw["언급량"],
                "뉴스증감": kw["증감"],
                "판독": _read_signal(s_delta, kw["증감"]),
                "url": kw["url"],
            }
        )
    df = pd.DataFrame(rows).sort_values("검색증감", ascending=False)
    return df, live


# ══════════════════════════════════════════════
# 테마 시그널 보드 — 수급·주가·검색 3축 러프 진단 → 액션 라벨
# 부호 기반 단순 판정 (정교화는 실데이터 축적 후 백테스트로)
# ══════════════════════════════════════════════
def demo_theme_flows(n_weeks: int = 8) -> pd.DataFrame:
    """테마별 주간 투자자 수급 데모 (억원). 스마트머니 = 외국인+기관(금융투자 제외).
    실운영 시 테마 대표종목 바스켓의 KRX 투자자별 순매수로 대체."""
    weeks = week_labels(n_weeks)
    rng = np.random.default_rng(11)
    rows = []
    for theme in THEMES:
        phase = rng.uniform(0, 2 * np.pi)
        scale = rng.uniform(80, 400)
        for i, wk in enumerate(weeks):
            smart = np.sin(phase + i * 0.8) * scale + rng.normal(0, scale * 0.35)
            # 개인은 스마트머니에 후행(위상 지연)하는 경향을 데모에 반영
            retail = np.sin(phase + i * 0.8 - 1.6) * scale * 0.9 + rng.normal(0, scale * 0.35)
            rows.append(
                {"주차": wk, "테마": theme, "스마트머니": round(smart, 1), "개인": round(retail, 1)}
            )
    return pd.DataFrame(rows)


# 테마 ↔ 검색 키워드 매핑 (매핑 없는 테마는 데모 증감 사용)
THEME_SEARCH_MAP = {
    "반도체": "AI반도체",
    "방산": "K-방산",
    "배당": "월배당",
    "조선": "조선",
    "2차전지": "2차전지",
    "금·원자재": "금 투자",
    "채권·금리": "금리 인하",
}


PRICE_FLAT = 1.0  # 4주 수익률 ±1% 이내는 보합으로 취급 (확산기 오판 방지)


def signal_label(smart4: float, retail4: float, price4: float) -> str:
    """러프 판정: 네 단계 조건을 병행 검사한 뒤 판단한다 (순차 우선순위 없음).

    조건 정의 —
      태동기 = 외인·기관+ & 개인 미유입 / 확산기 = 가격 +1% 초과 상승 & 개인+ /
      과열기 = 외인·기관− & 개인+ (교대 구조) / 쇠퇴기 = 모두 이탈 & 가격 비상승
    판정 —
      정확히 1개 참 → 해당 단계 / 확산기·과열기 동시 참 → '확산→과열' 전환 구간
      (논리상 동시 성립 가능한 조합은 이 둘뿐) / 모두 거짓 → 관망(판정 유보)."""
    matches = []
    if smart4 > 0 and retail4 <= 0:
        matches.append("태동기")
    if price4 > PRICE_FLAT and retail4 > 0:
        matches.append("확산기")
    if smart4 < 0 and retail4 > 0:
        matches.append("과열기")
    if smart4 < 0 and retail4 <= 0 and price4 <= 0:
        matches.append("쇠퇴기")

    if len(matches) == 1:
        return matches[0]
    if set(matches) == {"확산기", "과열기"}:
        return "확산→과열"
    return "관망"


LABEL_ORDER = {"확산기": 0, "태동기": 1, "확산→과열": 2, "과열기": 3, "쇠퇴기": 4, "관망": 5}


def theme_signal_board(
    flows: pd.DataFrame,
    theme_returns: pd.DataFrame,
    sel_week: str,
    search_deltas: dict[str, float],
) -> pd.DataFrame:
    """테마별 [스마트머니·개인 4주 수급, 4주 수익률, 검색 증감] + 액션 라벨."""
    weeks = list(dict.fromkeys(flows["주차"]))
    if sel_week not in weeks:
        return pd.DataFrame()
    end = weeks.index(sel_week) + 1
    window = weeks[max(0, end - 4) : end]
    rng = np.random.default_rng(23)

    rows = []
    for theme in sorted(flows["테마"].unique()):
        f4 = flows[(flows["테마"] == theme) & (flows["주차"].isin(window))]
        r4 = theme_returns[
            (theme_returns["테마"] == theme) & (theme_returns["주차"].isin(window))
        ]["수익률"].sum()
        smart4 = f4["스마트머니"].sum()
        retail4 = f4["개인"].sum()
        kw = THEME_SEARCH_MAP.get(theme)
        search_d = search_deltas.get(kw) if kw else None
        if search_d is None:
            search_d = round(float(rng.normal(0, 12)), 1)  # 미매핑 테마 데모값
        rows.append(
            {
                "테마": theme,
                "스마트머니4주": round(smart4, 0),
                "개인4주": round(retail4, 0),
                "가격4주": round(float(r4), 1),
                "검색증감": search_d,
                "라벨": signal_label(smart4, retail4, r4),
            }
        )
    df = pd.DataFrame(rows)
    df["_ord"] = df["라벨"].map(LABEL_ORDER)
    return df.sort_values(["_ord", "가격4주"], ascending=[True, False]).drop(columns="_ord")


# ══════════════════════════════════════════════
# 실시간 뉴스 키워드 언급량 — 구글 뉴스 RSS (키 불필요, 실데이터)
# ══════════════════════════════════════════════
# 사전 매칭 방식: 조잡한 형태소 토큰화 대신 금융·테마 사전으로 헤드라인 매칭
NEWS_KW_PATTERNS = [
    ("반도체", r"반도체"), ("AI", r"AI|인공지능"), ("2차전지", r"2차전지|이차전지"),
    ("방산", r"방산|방위산업"), ("조선", r"조선"), ("은행", r"은행"), ("보험", r"보험"),
    ("바이오", r"바이오|제약"), ("배당", r"배당"), ("금리", r"금리"), ("채권", r"채권"),
    ("금 현물", r"금값|금 시세|금현물|골드"), ("원자력", r"원자력|원전|SMR"),
    ("전력", r"전력|전선"), ("미국주식", r"미국|나스닥|S&P|월가"), ("커버드콜", r"커버드콜"),
    ("리츠", r"리츠"), ("밸류업", r"밸류업"), ("연금", r"연금|퇴직연금|IRP"),
    ("코스피", r"코스피"), ("코스닥", r"코스닥"), ("엔비디아", r"엔비디아"),
    ("비트코인", r"비트코인|가상자산"), ("상장폐지", r"상장폐지|상폐"), ("신규상장", r"신규 상장|상장[^폐]"),
]


# 브랜드별 검색어 — 브랜드명만으로는 동음이의어가 섞인다.
# (SOL=솔 음악·솔루션, PLUS=플러스 일반어, TIME=시간, RISE=상승)
_ISSUER_NEWS_QUERY = {
    "KODEX": "KODEX ETF",
    "TIGER": "TIGER ETF 미래에셋",
    "ACE": "ACE ETF 한국투자신탁운용",
    "SOL": "SOL ETF 신한자산운용",
    "HANARO": "HANARO ETF NH아문디",
    "RISE": "RISE ETF KB자산운용",
    "PLUS": "PLUS ETF 한화자산운용",
    "TIME": "TIME ETF 타임폴리오",
    "KIWOOM": "KIWOOM ETF 키움투자자산운용",
    "1Q": "1Q ETF 하나자산운용",
}


def _fetch_issuer_news_one(issuer: str, n: int = 3, end: dt.date | None = None) -> list[dict]:
    """브랜드 하나의 최신 기사 — 구글 뉴스 RSS. 키 불필요."""
    q = _ISSUER_NEWS_QUERY.get(issuer, f"{issuer} ETF")
    r = requests.get(
        f"https://news.google.com/rss/search?q={quote(_gnews_window(q, end, 30))}&hl=ko&gl=KR&ceid=KR:ko",
        headers={"User-Agent": "Mozilla/5.0"}, timeout=8,
    )
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.findall(".//item")[:n]:
        t, l, d = it.find("title"), it.find("link"), it.find("pubDate")
        if t is None or not t.text:
            continue
        # 구글 뉴스 제목은 '기사제목 - 매체명' 형식이라 매체를 분리한다
        title, _, source = (t.text or "").rpartition(" - ")
        out.append({
            "title": (title or t.text).strip(),
            "source": source.strip(),
            "url": l.text if l is not None else "#",
            "date": (d.text or "")[5:16] if d is not None else "",
        })
    return out


ISSUER_NEWS_STATUS: dict[str, str] = {}


def fetch_issuer_news(n_per_issuer: int = 3, end: dt.date | None = None) -> dict[str, list[dict]]:
    """모니터링 브랜드의 최신 뉴스를 병렬 수집.

    예전에는 제목이 data.py에 하드코딩돼 있어(예시 문구) 시간이 지나도 바뀌지
    않았다 — 다른 섹션이 전부 실데이터인데 여기만 데모로 남아 있었다.
    유튜브와 같은 이유로 동시성을 낮춘다(구글 뉴스도 과다 요청 시 429를 준다)."""
    out: dict[str, list[dict]] = {}
    ISSUER_NEWS_STATUS.clear()
    with ThreadPoolExecutor(max_workers=3) as ex:
        futures = {ex.submit(_fetch_issuer_news_one, b, n_per_issuer, end): b for b in ISSUERS}
        for fut, brand in futures.items():
            try:
                out[brand] = fut.result()
            except Exception as e:
                out[brand] = []
                ISSUER_NEWS_STATUS[brand] = f"{type(e).__name__}: {e}"
    return out


def fetch_news_mentions(query: str = "ETF", max_kw: int = 12, end: dt.date | None = None):
    """구글 뉴스 RSS 헤드라인에서 키워드 언급량 집계.
    반환: (키워드 목록 [{키워드, 언급량, url}], 최근 기사 [{title, link}], 실데이터 여부)"""
    import re as _re
    try:
        r = requests.get(
            f"https://news.google.com/rss/search?q={quote(_gnews_window(query, end, 7))}&hl=ko&gl=KR&ceid=KR:ko",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=8,
        )
        root = ET.fromstring(r.content)
        items = root.findall(".//item")
        articles = []
        for it in items:
            t, l = it.find("title"), it.find("link")
            if t is not None and t.text:
                articles.append({"title": t.text, "link": l.text if l is not None else "#"})
        if not articles:
            return [], [], False
        counts = []
        for name, pat in NEWS_KW_PATTERNS:
            n = sum(1 for a in articles if _re.search(pat, a["title"]))
            if n > 0:
                counts.append({
                    "키워드": name, "언급량": n,
                    "url": f"https://news.google.com/rss/search?q={quote(name + ' ETF')}" .replace("/rss", "")
                           + "&hl=ko&gl=KR&ceid=KR%3Ako",
                })
        counts.sort(key=lambda x: -x["언급량"])
        return counts[:max_kw], articles[:30], True
    except Exception:
        return [], [], False
