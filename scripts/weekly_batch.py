"""주간 배치 수집기 — 섹터 시그널 보드(상대강도 국면)용 실데이터 (26개 섹터·테마).

실행: 주 1회 (금요일 장마감 후) 로컬에서
  python scripts/weekly_batch.py
필요: KRX_ID / KRX_PW 환경변수 (KRX 정보데이터시스템 로그인)

산출: data/signal_board.json

구성 (3계층):
- 1군 KRX 공식 섹터지수 17개 — 가격 = 지수, 수급 명부 = 지수 구성종목
- 2군 마케팅 테마 5개 (KRX 지수 부재) — 가격 = KODEX ETF, 수급 명부 = ETF PDF
- 3군 해외 테마 4개 — 가격 = KODEX 해외 ETF, 벤치마크도 해외(KODEX 미국S&P500)

  ※ 3군을 분리한 이유: 국내 반도체 지수가 과열기여도 미국 반도체가 과열기인 것은
    아니다. 기초시장이 다르면 국면도 다르므로 판정을 분리한다. 벤치마크로 원화표시
    KODEX 미국S&P500을 쓰면 분자·분모 모두 원화라 환율 효과가 상쇄된다.
  ※ 3군은 구성종목이 해외 주식이라 KRX 투자자별 순매수가 존재하지 않는다 → 수급 없음.

방법론:
- 단계: 상대강도 국면 — 상대강도(가격/벤치마크)의 26주 평균 대비 수준 × 4주/13주 평균 모멘텀
  (RRG에서 착안. JdK RS-Ratio·RS-Momentum 원 공식은 비공개라 계산식·기간은 직접 정했다. 13주 = 정확히 한 분기 —
   2026-12에 12주에서 바꿨다. 이번 주 국면 변화 0건, 최근 12주 312건 중 11건만 달라짐)
  (수준−·모멘텀+ = 태동기 / +·+ = 확산기 / +·− = 과열기 / −·− = 쇠퇴기)
- 수급 확인: 구성종목의 최근 13주(분기) 순매수 합의 부호 — 큰손(외국인+기관) × 개인 2×2
  (태동형 큰손+/개인− · 확산형 +/+ · 과열형 −/+ · 쇠퇴형 −/−)
  ※ 13주 창 선택 근거: 2·4주는 부호가 연 10~18회 뒤집혀 판독 불가, 13주는 연 ~4회로 안정 (실측)
"""

import json
import os
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

warnings.filterwarnings("ignore")
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "signal_board.json"
HIST = ROOT / "data" / "signal_board_history.json"   # 주차별 보관
BENCH = "KRX 300"               # KRX 300 — 국내 섹터 기본 벤치마크(지수명)
BENCH_US = "379800"             # KODEX 미국S&P500 — 해외 섹터 벤치마크(원화표시)
BENCH_LABEL = {"KRX300": "KRX 300", "US": "KODEX 미국S&P500"}

# ── 22개 명부: price = ("index"|"etf", 코드) / roster = ("krx_index"|"etf_pdf", 코드)
SECTORS = [
    # 1군 — KRX 공식 섹터지수 17
    {"name": "반도체",     "price": ("index", "KRX 반도체"), "roster": ("krx_index", "5044"), "kodex": "KODEX 반도체"},
    {"name": "은행",       "price": ("index", "KRX 은행"), "roster": ("krx_index", "5046"), "kodex": "KODEX 은행"},
    {"name": "자동차",     "price": ("index", "KRX 자동차"), "roster": ("krx_index", "5043"), "kodex": "KODEX 자동차"},
    {"name": "헬스케어",   "price": ("index", "KRX 헬스케어"), "roster": ("krx_index", "5045"), "kodex": "KODEX 헬스케어"},  # KRX 헬스케어 추종 (KODEX 바이오는 FnGuide 바이오 지수)
    {"name": "에너지화학", "price": ("index", "KRX 에너지화학"), "roster": ("krx_index", "5048"), "kodex": "KODEX 에너지화학"},
    {"name": "철강",       "price": ("index", "KRX 철강"), "roster": ("krx_index", "5049"), "kodex": "KODEX 철강"},
    {"name": "방송통신",   "price": ("index", "KRX 방송통신"), "roster": ("krx_index", "5051"), "kodex": ""},
    {"name": "건설",       "price": ("index", "KRX 건설"), "roster": ("krx_index", "5052"), "kodex": "KODEX 건설"},
    {"name": "증권",       "price": ("index", "KRX 증권"), "roster": ("krx_index", "5054"), "kodex": "KODEX 증권"},
    {"name": "기계장비",   "price": ("index", "KRX 기계장비"), "roster": ("krx_index", "5055"), "kodex": "KODEX 기계장비"},
    {"name": "보험",       "price": ("index", "KRX 보험"), "roster": ("krx_index", "5056"), "kodex": "KODEX 보험"},
    {"name": "운송",       "price": ("index", "KRX 운송"), "roster": ("krx_index", "5057"), "kodex": "KODEX 운송"},
    {"name": "경기소비재", "price": ("index", "KRX 경기소비재"), "roster": ("krx_index", "5061"), "kodex": "KODEX 경기소비재"},
    {"name": "필수소비재", "price": ("index", "KRX 필수소비재"), "roster": ("krx_index", "5062"), "kodex": "KODEX 필수소비재"},
    {"name": "K콘텐츠",    "price": ("index", "KRX K콘텐츠"), "roster": ("krx_index", "5063"), "kodex": "KODEX K콘텐츠"},
    {"name": "정보기술",   "price": ("index", "KRX 정보기술"), "roster": ("krx_index", "5064"), "kodex": "KODEX IT"},
    {"name": "유틸리티",   "price": ("index", "KRX 유틸리티"), "roster": ("krx_index", "5065"), "kodex": ""},  # 국내 유틸리티 ETF는 전 운용사 미보유 — 방송통신과 같은 라인업 공백
    # 2군 — 마케팅 테마 (KRX 섹터지수 부재 → KODEX ETF)
    {"name": "방산",       "price": ("etf", "0080G0"), "roster": ("etf_pdf", "0080G0"), "kodex": "KODEX 방산TOP10"},
    {"name": "2차전지",    "price": ("etf", "305720"), "roster": ("etf_pdf", "305720"), "kodex": "KODEX 2차전지산업"},
    {"name": "조선",       "price": ("etf", "0115D0"), "roster": ("etf_pdf", "0115D0"), "kodex": "KODEX 조선TOP10"},
    {"name": "AI·전력",    "price": ("etf", "487240"), "roster": ("etf_pdf", "487240"), "kodex": "KODEX AI전력핵심설비"},
    {"name": "원자력",     "price": ("etf", "0098F0"), "roster": ("etf_pdf", "0098F0"), "kodex": "KODEX 원자력SMR"},
    # 3군 — 해외 테마 (벤치마크 = KODEX 미국S&P500 · 수급 미집계)
    {"name": "미국반도체",  "price": ("etf", "390390"), "roster": None, "bench": "US", "kodex": "KODEX 미국반도체"},
    {"name": "미국AI전력",  "price": ("etf", "487230"), "roster": None, "bench": "US", "kodex": "KODEX 미국AI전력핵심인프라"},
    {"name": "미국AI테크",  "price": ("etf", "485540"), "roster": None, "bench": "US", "kodex": "KODEX 미국AI테크TOP10"},
    {"name": "미국우주항공", "price": ("etf", "0167Z0"), "roster": None, "bench": "US", "kodex": "KODEX 미국우주항공"},
]

TODAY = date.today()

# 데이터 출처: KRX Open API (openapi.krx.co.kr). 예전에는 pykrx로 화면용
# 엔드포인트를 긁었는데, 이용약관 제10조 제2호(자동화 수단을 통한 무단 수집)
# 위반으로 IP가 1일 차단됐다(실측 2026-08-01). 공식 경로로 옮겼다.
#
# 요청 수: 주 1회씩 53주 × 2종 = 106회(첫 실행), 이후 캐시로 주 2회.
# 한도 10,000회/일 대비 1% 수준이라 재차단 위험이 없다.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kis_api import INVESTOR_FIELDS, KisApiError, investor_daily, to_eok  # noqa: E402
from krx_api import KrxApiError, series_from, snapshots, trading_dates  # noqa: E402

UNIVERSE = ROOT / "data" / "sector_universe.json"
FLOW_WEEKS = 13                 # 수급 창 — 13주(분기) 순매수 합
RS_LONG, RS_MID, RS_SHORT = 26, 13, 4   # RS수준 기준(반년) · 모멘텀 중기(분기) · 단기(약 1개월)
IDX_SVC = "idx/krx_dd_trd"      # 지수 — 섹터지수 17 + KRX 300이 한 응답에 온다
ETF_SVC = "etp/etf_bydd_trd"    # ETF — 전 종목 시세·NAV·순자산·상장좌수



def flow_signature(big: float, indiv: float) -> str:
    """13주 순매수 부호 2×2 → 수급 시그니처.
    태동형: 큰손+ 개인− / 확산형: +/+ / 과열형: −/+ / 쇠퇴형: −/−"""
    if big > 0:
        return "확산형" if indiv > 0 else "태동형"
    return "과열형" if indiv > 0 else "쇠퇴형"


def quad(ratio: float, mom: float) -> str:
    if ratio >= 0 and mom >= 0:
        return "확산기"
    if ratio < 0 and mom >= 0:
        return "태동기"
    if ratio >= 0 and mom < 0:
        return "과열기"
    return "쇠퇴기"


def price_metrics(w: "pd.Series", bw: "pd.Series") -> dict:
    """주간 가격·벤치마크 시계열 → 상대강도 국면 지표. 시계열 끝 주가 판정 주다.

    과거 주차 재계산(board_history.py)도 이 함수를 쓴다 — 두 경로의 판정이
    갈라지지 않게 공식은 여기 한 곳에만 둔다. w는 최근 53주(52주 백분위 기준)."""
    row: dict = {}
    px = w
    if len(w) >= 2:
        row["주간수익률"] = round(float((w.iloc[-1] / w.iloc[-2] - 1) * 100), 2)
    rs = (w / bw).dropna()
    if len(rs) < 27:
        row.update({"단계": "관망", "비고": f"이력 {len(rs)}주 — 26주 미달"})
        return row

    def _rrg(lag: int = 0) -> tuple[float, float]:
        sub = rs.iloc[: len(rs) - lag] if lag else rs
        r = (sub.iloc[-1] / sub.rolling(RS_LONG).mean().iloc[-1] - 1) * 100
        m = (sub.rolling(RS_SHORT).mean().iloc[-1] / sub.rolling(RS_MID).mean().iloc[-1] - 1) * 100
        return float(r), float(m)
    ratio, mom = _rrg()
    path = [quad(*_rrg(lag)) for lag in (8, 4, 0)]
    # 전주 국면은 직전 산출 파일이 아니라 같은 공식으로 지난주를 다시 계산한다.
    # 파일을 쓰면 같은 주를 다시 돌렸을 때 '같은 주의 이전 실행'이 전주가 되고
    # (실측 2026-12-11: 목→목 실행분이 전주로 남아 AI·전력 쇠퇴→과열 전환을 놓쳤다),
    # 공식을 바꾼 첫 주에는 공식 차이가 국면 변화처럼 잡힌다.
    if len(rs) >= RS_LONG + 2:
        row["전주단계"] = quad(*_rrg(1))
    row.update({
        "단계": quad(ratio, mom),
        "RS수준": round(ratio, 1), "RS모멘텀": round(mom, 1),
        "초과수익4주": round(float((w.iloc[-1] / w.iloc[-5] - 1) * 100 - (bw.iloc[-1] / bw.iloc[-5] - 1) * 100), 1),
        "가격백분위52주": round(float(px.rank(pct=True).iloc[-1]) * 100),
        "궤적": "→".join(path),
    })
    return row


def flow_sums(daily: dict, week_end: date) -> tuple[dict, dict]:
    """일별 투자자 매매 {YYYYMMDD: KIS 행} → (week_end까지 13주 합, 그 주 합) 억원."""
    week_start = week_end - timedelta(days=4)
    lo = (week_end - timedelta(weeks=FLOW_WEEKS)).strftime("%Y%m%d")
    hi = week_end.strftime("%Y%m%d")
    w_lo = week_start.strftime("%Y%m%d")
    tot = {k: 0.0 for k in INVESTOR_FIELDS}
    wk1 = {k: 0.0 for k in INVESTOR_FIELDS}
    for dd, d in daily.items():
        if len(dd) != 8 or dd <= lo or dd > hi:
            continue
        for name, fld in INVESTOR_FIELDS.items():
            v = to_eok(d.get(fld))
            tot[name] += v
            if w_lo <= dd <= hi:
                wk1[name] += v
    return tot, wk1


def main():
    if not os.environ.get("KRX_API_KEY"):
        sys.exit("KRX_API_KEY 환경변수가 필요합니다 (openapi.krx.co.kr 인증키).")

    print(f"[배치 시작] {TODAY.isoformat()} · {len(SECTORS)}개 섹터")

    # SECTORS의 KODEX 상품명이 실제 상장 목록에 있는지 확인한다.
    # 없는 이름을 두면 순자산 조회가 실패해 '확인 필요'로 빠지고, 착수 판정에서
    # 조용히 제외된다(실측: 'KODEX 유틸리티'는 실존하지 않는데 매핑돼 있었다).
    try:
        import data as _D
        _live = {_D._norm_etf(e["종목명"])
                 for e in json.loads((ROOT / "data" / "etf_flows.json").read_text()).get("etfs", [])}
        _miss = []
        for c in SECTORS:
            for one in [x.strip() for x in (c.get("kodex") or "").split("·") if x.strip()]:
                nm = one if one.startswith("KODEX") else f"KODEX {one}"
                if _D._norm_etf(nm) not in _live:
                    _miss.append(f'{c["name"]}→{nm}')
        if _miss:
            print(f"  [경고] 실재하지 않는 KODEX 매핑 {len(_miss)}건 — {', '.join(_miss)}")
    except Exception:
        pass

    # 전주 단계 (직전 산출물에서) — 브리핑의 '단계 전환' 감지용
    prev_stages: dict[str, str] = {}
    # 직전 수급 — ETF PDF가 실패했을 때 빈 값으로 덮지 않기 위해 보관한다.
    # 수집 실패를 데이터 손실로 만들면 안 된다(가격 판정은 되는데 수급만 사라진다).
    prev_flows: dict[str, dict] = {}
    # 직전 시세·국면 — 수급과 같은 이유로 보관한다. 지금까지는 시세가 실패하면
    # 그냥 '관망'으로 덮어써서 멀쩡하던 RS·국면이 통째로 사라졌다(실측 2026-07-31).
    prev_px: dict[str, dict] = {}
    prev_asof = ""
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text())
            prev_asof = prev.get("asof", "")
            prev_stages = {r["섹터"]: r.get("단계", "") for r in prev.get("board", [])}
            prev_flows = {r["섹터"]: r for r in prev.get("board", []) if r.get("구성종목수")}
            prev_px = {r["섹터"]: r for r in prev.get("board", [])
                       if r.get("RS수준") is not None}
        except Exception:
            pass
    # ── 시세 수집 — 거래일을 지수 API로 정하고 두 소스를 같은 날짜에 맞춘다.
    # 휴장일에 지수는 0건, ETF는 종가가 빈 행을 주므로 각자 되짚으면 어긋난다.
    try:
        dates = trading_dates(weeks=53)   # 기준일은 krx_api 기본값(어제 — 오늘 시세는 미공개)
        isnap = snapshots(IDX_SVC, dates)
        esnap = snapshots(ETF_SVC, dates)
    except KrxApiError as e:
        sys.exit(f"KRX Open API 조회 실패 — {e}")
    if len(isnap) < 27:
        sys.exit(f"지수 이력 {len(isnap)}주 — 26주 미달로 판정 불가")

    bench_w = series_from(isnap, "IDX_NM", "CLSPRC_IDX", BENCH)
    # 해외 섹터용 — 원화표시 미국 대표 ETF (분자·분모 모두 원화라 환율이 상쇄된다)
    bench_us_w = series_from(esnap, "ISU_CD", "TDD_CLSPRC", BENCH_US)
    BENCH_W = {"KRX300": bench_w, "US": bench_us_w}
    week_end = bench_w.index[-1].date()
    week_start = week_end - timedelta(days=4)
    print(f"  시세 {len(dates)}주 · 마지막 완결 주 {week_start}~{week_end}")

    def price_of(cfg) -> "pd.Series":
        kind, code = cfg["price"]
        if kind == "index":
            return series_from(isnap, "IDX_NM", "CLSPRC_IDX", code)
        return series_from(esnap, "ISU_CD", "TDD_CLSPRC", code)

    # ── 구성종목 명부 — Open API에 지수 구성종목이 없어 마지막 수집분을 쓴다
    roster: dict[str, list[str]] = {}
    roster_asof = ""
    try:
        u = json.loads(UNIVERSE.read_text())
        roster_asof = u.get("asof", "")
        for sec in u.get("sectors", []):
            if sec.get("군") == "해외":
                continue
            roster[sec["섹터"]] = [m["티커"] for m in sec.get("종목", []) if m.get("티커")]
    except Exception as e:
        print(f"  [경고] 구성종목 명부 읽기 실패 ({type(e).__name__}) — 수급 집계 생략")

    kis_on = bool(os.environ.get("KIS_APP_KEY") and os.environ.get("KIS_APP_SECRET"))
    n_stk = len({t for v in roster.values() for t in v})
    print(f"  구성종목 {n_stk}종 ({roster_asof} 명부) · 수급 "
          + ("KIS 수집" if kis_on else "건너뜀(키 미설정)"))

    # 13주(65영업일)를 채우려면 30영업일 응답을 세 번 이어 붙인다.
    # 같은 종목이 여러 섹터에 들어가므로(408종 중 71종 중복) 캐시가 꼭 필요하다.
    _flow_cache: dict[str, tuple[dict, dict] | None] = {}
    _anchors = [d for d in (dates.get(w) for w in sorted(dates)[::-1][:13:6]) if d]

    def stock_flow(tk: str):
        """(13주 합, 마지막 완결 주) 각각 {개인·외국인·기관·연기금: 억원}. 실패 시 None."""
        if tk in _flow_cache:
            return _flow_cache[tk]
        daily: dict[str, dict] = {}
        for a in _anchors:
            try:
                for d in investor_daily(tk, a):
                    daily[d.get("stck_bsop_date", "")] = d
            except Exception:
                # 종목 하나가 실패해도 나머지는 계속 간다 — 예외 종류를 가리지 않는다.
                # KisApiError만 잡았다가 ReadTimeout이 튀어나와 배치 전체가 죽었다.
                continue
        if not daily:
            _flow_cache[tk] = None
            return None
        tot, wk1 = flow_sums(daily, week_end)
        _flow_cache[tk] = (tot, wk1)
        return _flow_cache[tk]

    FLOW_KEYS = ("외국인13주억", "연기금13주억", "개인13주억", "큰손13주억",
                 "외국인1주억", "연기금1주억", "개인1주억", "구성종목수")

    board = []
    px_failed: list[str] = []
    for cfg in SECTORS:
        name = cfg["name"]
        bkey = cfg.get("bench", "KRX300")
        bw = BENCH_W[bkey]
        row = {"섹터": name,
               "군": "해외" if bkey != "KRX300" else ("테마" if cfg["price"][0] == "etf" else "KRX섹터"),
               "벤치마크": BENCH_LABEL[bkey], "KODEX": cfg["kodex"],
               # 이 섹터의 국면을 어떤 가격으로 재는지 — 상품 → 섹터 배정(data.product_sector)이
               # '기초지수가 섹터 기준과 같은 상품'을 찾을 때 쓴다
               "가격기준": {"종류": cfg["price"][0], "코드": cfg["price"][1]}}
        # ── 가격 → 상대강도 국면
        try:
            w = price_of(cfg)
            row.update(price_metrics(w, bw))
        except Exception as e:
            px_failed.append(name)
            keep = prev_px.get(name)
            if keep:
                # 시세를 못 받았다고 국면을 지우면 안 된다 — 직전 판정을 남기고
                # 언제 것인지 밝힌다(수급과 같은 원칙).
                for k in ("단계", "RS수준", "RS모멘텀", "주간수익률",
                          "초과수익4주", "가격백분위52주", "궤적"):
                    if k in keep:
                        row[k] = keep[k]
                row["비고"] = f"시세 실패({type(e).__name__}) — {prev_asof} 판정 유지"
            else:
                row.update({"단계": "관망", "비고": f"시세 실패: {type(e).__name__}"})

        # ── 수급 — 구성종목의 투자자별 순매수 합 (한국투자증권 KIS API)
        # KRX Open API에는 투자자별 데이터가 없어 증권사 API로 받는다.
        # 구성종목 명부는 data/sector_universe.json의 마지막 수집분을 쓴다
        # (지수 구성종목 API도 Open API에 없다. 구성은 자주 바뀌지 않는다).
        if not cfg.get("roster"):
            row["수급비고"] = "해외 구성종목 — 국내 투자자별 순매수 미제공"
        elif not roster.get(name):
            row["수급비고"] = "구성종목 명부 없음 — sector_universe.json 확인 필요"
        elif not kis_on:
            keep = prev_flows.get(name)
            if keep:
                for k in FLOW_KEYS:
                    if k in keep:
                        row[k] = keep[k]
                row["수급비고"] = f"{prev_asof} 수집분 — KIS 키 미설정으로 갱신 안 됨"
            else:
                row["수급비고"] = "투자자별 순매수 미수집 — KIS_APP_KEY 미설정"
        else:
            acc = {k: 0.0 for k in INVESTOR_FIELDS}
            acc1 = {k: 0.0 for k in INVESTOR_FIELDS}
            used = 0
            for tk in roster[name]:
                f = stock_flow(tk)
                if f is None:
                    continue
                for k in INVESTOR_FIELDS:
                    acc[k] += f[0][k]
                    acc1[k] += f[1][k]
                used += 1
            if used:
                big = acc["외국인"] + acc["기관"]   # 외국인+기관 = 큰손
                row.update({
                    "외국인13주억": round(acc["외국인"]),
                    "연기금13주억": round(acc["연기금"]),
                    "개인13주억": round(acc["개인"]),
                    "큰손13주억": round(big),
                    "외국인1주억": round(acc1["외국인"]),
                    "연기금1주억": round(acc1["연기금"]),
                    "개인1주억": round(acc1["개인"]),
                    "구성종목수": used,
                    "수급기준일": TODAY.isoformat(),
                })
            else:
                keep = prev_flows.get(name)
                if keep:
                    for k in FLOW_KEYS:
                        if k in keep:
                            row[k] = keep[k]
                    row["수급비고"] = f"수급 조회 실패 — {prev_asof} 수집분 유지"
                else:
                    row["수급비고"] = "수급 조회 실패"

        if "전주단계" not in row and prev_stages.get(name):   # 시세 실패 시에만 직전 파일 값
            row["전주단계"] = prev_stages[name]
        print(f"  - {name}: {row.get('단계','?')} (수급 {row.get('구성종목수','–')}종목)")
        board.append(row)

    # 대량 실패면 아예 쓰지 않는다. 세션이 끊기면 그 뒤 섹터가 줄줄이 실패하는데,
    # 그대로 덮어쓰면 멀쩡하던 지난주 보드를 잃는다(실측: 26개 중 15개가 관망으로 덮임).
    # 절반 넘게 실패했으면 파일을 건드리지 않고 비정상 종료해 커밋을 막는다.
    if len(px_failed) > len(SECTORS) // 2:
        sys.exit(f"시세 실패 {len(px_failed)}/{len(SECTORS)} — KRX 세션이 끊긴 것으로 "
                 f"보입니다. 기존 보드를 보존하고 중단합니다: {', '.join(px_failed[:6])}…")
    if px_failed:
        print(f"[경고] 시세 실패 {len(px_failed)}개 — {', '.join(px_failed)}")

    OUT.parent.mkdir(exist_ok=True)
    bench_wk_ret = round(float((bench_w.iloc[-1] / bench_w.iloc[-2] - 1) * 100), 2)
    result = {"asof": TODAY.isoformat(), "benchmark": "KRX 300",
              "benchmark_해외": "KODEX 미국S&P500",
              "주간구간": f"{week_start.isoformat()} ~ {week_end.isoformat()}",
              "벤치주간수익률": bench_wk_ret,
              "벤치주간수익률_해외": round(float((bench_us_w.iloc[-1] / bench_us_w.iloc[-2] - 1) * 100), 2),
              "지표버전": "상대강도 국면 26/13/4주 · 수급 13주 부호(2×2)", "board": board}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2))

    # 주차별 보관 — 앱에서 분석 주차를 과거로 고르면 그 주의 보드를 띄운다.
    # 최신 파일만 덮어쓰면 지난주 판정이 사라진다(과거분은 board_history.py로 백필).
    try:
        sys.path.insert(0, str(ROOT))
        import data as _D
        hist = json.loads(HIST.read_text()) if HIST.exists() else {"weeks": {}}
        hist.setdefault("weeks", {})[_D.week_label_of(week_end.isoformat())] = result
        HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1))
    except Exception as e:
        print(f"  [경고] 주차별 보관 실패 ({type(e).__name__})")
    n = sum(1 for r in board if r.get("단계") != "쇠퇴기")
    print(f"[완료] {OUT} — {len(board)}개 (비쇠퇴 {n}개)")


if __name__ == "__main__":
    main()
