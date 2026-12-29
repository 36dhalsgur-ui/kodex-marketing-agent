"""과거 주차 섹터 시그널 보드 — 현재 판정 공식으로 지난 주들을 다시 계산한다.

실행 (1회 백필 · 공식을 바꾼 뒤 재계산할 때):
  python scripts/board_history.py            # etf_flows의 전 주차
  python scripts/board_history.py 12월 3주    # 특정 주차만
필요: KRX_API_KEY · KIS_APP_KEY / KIS_APP_SECRET (수급)

산출: data/signal_board_history.json  {"weeks": {"12월 4주": <signal_board와 같은 구조>}}

왜 git의 당시 산출물을 쓰지 않나: 12/11 이전 판정은 기간(12주)·섹터 수(22개)가
지금과 달라, 주차끼리 비교하면 공식 차이가 국면 변화처럼 보인다. 가격은 KRX
Open API 주간 스냅샷(캐시)을, 수급은 KIS 일별 투자자 매매를 그 주 금요일까지
잘라 weekly_batch와 같은 함수(price_metrics·flow_sums)로 계산한다.

한계: 구성종목 명부(sector_universe.json)는 현재 명부를 쓴다 — 과거 명부는 저장돼
있지 않다. 지수 구성은 정기변경(연 1~2회) 때만 바뀐다.
"""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import data as D  # noqa: E402
import weekly_batch as WB  # noqa: E402
from kis_api import investor_daily  # noqa: E402
from krx_api import series_from, snapshots, trading_dates  # noqa: E402

OUT = ROOT / "data" / "signal_board_history.json"
KIS_CACHE = ROOT / "data" / "cache" / "kis_daily"
PX_WEEKS = 53          # weekly_batch와 같은 창 — 52주 백분위가 같은 기준이 되게


def label_fridays(labels: list[str], last: date) -> dict[str, date]:
    """주차 라벨 → 그 주 금요일. etf_flows 라벨 규칙(week_label_of)을 거꾸로 찾는다."""
    out: dict[str, date] = {}
    fri = last - timedelta(days=(last.weekday() - 4) % 7)
    for _ in range(80):
        lb = D.week_label_of(fri.isoformat())
        if lb in labels and lb not in out:
            out[lb] = fri
        fri -= timedelta(weeks=1)
    return out


def kis_daily(tk: str, lo: date, hi: date) -> dict:
    """종목 일별 투자자 매매 — 디스크 캐시. 과거 날짜 값은 바뀌지 않는다."""
    KIS_CACHE.mkdir(parents=True, exist_ok=True)
    cf = KIS_CACHE / f"{tk}.json"
    daily: dict = {}
    if cf.exists():
        try:
            daily = json.loads(cf.read_text())
        except Exception:
            daily = {}
    have = sorted(daily)
    need_lo, need_hi = lo.strftime("%Y%m%d"), hi.strftime("%Y%m%d")
    if have and have[0] <= need_lo and have[-1] >= need_hi:
        return daily
    # 한 번에 30영업일 — 40일 간격 앵커로 구간을 덮는다
    a = hi
    while a >= lo - timedelta(days=10):
        try:
            for d in investor_daily(tk, a.strftime("%Y%m%d")):
                dd = d.get("stck_bsop_date", "")
                if dd:
                    daily[dd] = {k: d.get(k) for k in WB.INVESTOR_FIELDS.values()}
        except Exception:
            pass
        a -= timedelta(days=40)
    cf.write_text(json.dumps(daily))
    return daily


def build_week(fri: date, isnap, esnap, roster, flows_of) -> dict:
    def cut(s):
        s = s[s.index <= str(fri)]
        return s.iloc[-PX_WEEKS:]

    bench = {"KRX300": cut(series_from(isnap, "IDX_NM", "CLSPRC_IDX", WB.BENCH)),
             "US": cut(series_from(esnap, "ISU_CD", "TDD_CLSPRC", WB.BENCH_US))}
    board = []
    for cfg in WB.SECTORS:
        name = cfg["name"]
        bkey = cfg.get("bench", "KRX300")
        row = {"섹터": name,
               "군": "해외" if bkey != "KRX300" else ("테마" if cfg["price"][0] == "etf" else "KRX섹터"),
               "벤치마크": WB.BENCH_LABEL[bkey], "KODEX": cfg["kodex"],
               "가격기준": {"종류": cfg["price"][0], "코드": cfg["price"][1]}}
        kind, code = cfg["price"]
        w = cut(series_from(isnap, "IDX_NM", "CLSPRC_IDX", code) if kind == "index"
                else series_from(esnap, "ISU_CD", "TDD_CLSPRC", code))
        try:
            row.update(WB.price_metrics(w, bench[bkey]))
        except Exception as e:
            row.update({"단계": "관망", "비고": f"시세 부족: {type(e).__name__}"})

        if not cfg.get("roster"):
            row["수급비고"] = "해외 구성종목 — 국내 투자자별 순매수 미제공"
        elif not roster.get(name):
            row["수급비고"] = "구성종목 명부 없음"
        else:
            acc = {k: 0.0 for k in WB.INVESTOR_FIELDS}
            acc1 = {k: 0.0 for k in WB.INVESTOR_FIELDS}
            used = 0
            for tk in roster[name]:
                daily = flows_of(tk)
                if not daily:
                    continue
                tot, wk1 = WB.flow_sums(daily, fri)
                for k in WB.INVESTOR_FIELDS:
                    acc[k] += tot[k]
                    acc1[k] += wk1[k]
                used += 1
            if used:
                row.update({
                    "외국인13주억": round(acc["외국인"]), "연기금13주억": round(acc["연기금"]),
                    "개인13주억": round(acc["개인"]), "큰손13주억": round(acc["외국인"] + acc["기관"]),
                    "외국인1주억": round(acc1["외국인"]), "연기금1주억": round(acc1["연기금"]),
                    "개인1주억": round(acc1["개인"]), "구성종목수": used,
                    "수급기준일": fri.isoformat(),
                })
            else:
                row["수급비고"] = "수급 조회 실패"
        board.append(row)

    b, bu = bench["KRX300"], bench["US"]
    return {"asof": fri.isoformat(), "benchmark": "KRX 300", "benchmark_해외": "KODEX 미국S&P500",
            "주간구간": f"{(fri - timedelta(days=4)).isoformat()} ~ {fri.isoformat()}",
            "벤치주간수익률": round(float((b.iloc[-1] / b.iloc[-2] - 1) * 100), 2),
            "벤치주간수익률_해외": round(float((bu.iloc[-1] / bu.iloc[-2] - 1) * 100), 2),
            "지표버전": "상대강도 국면 26/13/4주 · 수급 13주 부호(2×2)",
            "재계산": "현재 공식으로 재계산 · 구성종목 명부는 현재 기준",
            "board": board}


def main():
    flows = D.load_etf_flows() or {}
    labels = flows.get("weeks", [])
    last = date.fromisoformat(flows.get("asof", date.today().isoformat()))
    fris = label_fridays(labels, last)
    want = [" ".join(sys.argv[1:])] if len(sys.argv) > 1 else labels
    targets = {lb: fris[lb] for lb in want if lb in fris}
    if not targets:
        sys.exit(f"대상 주차 없음 — {want}")
    f_lo, f_hi = min(targets.values()), max(targets.values())
    n_weeks = (last - f_lo).days // 7 + PX_WEEKS + 2
    print(f"[재계산] {len(targets)}주 ({f_lo}~{f_hi}) · 시세 {n_weeks}주")

    dates = trading_dates(weeks=n_weeks, end=f_hi + timedelta(days=1))
    isnap, esnap = snapshots(WB.IDX_SVC, dates), snapshots(WB.ETF_SVC, dates)

    roster: dict[str, list[str]] = {}
    u = json.loads(WB.UNIVERSE.read_text())
    for sec in u.get("sectors", []):
        if sec.get("군") != "해외":
            roster[sec["섹터"]] = [m["티커"] for m in sec.get("종목", []) if m.get("티커")]
    tks = sorted({t for v in roster.values() for t in v})
    k_lo = f_lo - timedelta(weeks=WB.FLOW_WEEKS + 1)
    print(f"  수급 {len(tks)}종 · {k_lo}~{f_hi}")
    mem: dict[str, dict] = {}
    for i, tk in enumerate(tks, 1):
        mem[tk] = kis_daily(tk, k_lo, f_hi)
        if i % 50 == 0:
            print(f"    {i}/{len(tks)}", flush=True)

    hist = json.loads(OUT.read_text()) if OUT.exists() else {"weeks": {}}
    for lb, fri in sorted(targets.items(), key=lambda x: x[1]):
        hist["weeks"][lb] = build_week(fri, isnap, esnap, roster, mem.get)
        st = [r.get("단계") for r in hist["weeks"][lb]["board"]]
        print(f"  - {lb} ({fri}): 확산기 {st.count('확산기')} · 태동기 {st.count('태동기')} · "
              f"과열기 {st.count('과열기')} · 쇠퇴기 {st.count('쇠퇴기')} · 관망 {st.count('관망')}")
    hist["생성"] = date.today().isoformat()
    OUT.write_text(json.dumps(hist, ensure_ascii=False, indent=1))
    print(f"[완료] {OUT}")


if __name__ == "__main__":
    main()
