"""주간 마케팅 리포트 — 인쇄(PDF)용 HTML 생성.

앱 대시보드는 요약본, 이 모듈은 전체본을 만든다.
브라우저에서 열어 인쇄(Ctrl/Cmd+P) → 'PDF로 저장'하면 리포트 PDF가 된다.
(WeasyPrint 등 시스템 라이브러리 의존 없이 동작하도록 인쇄 CSS만 사용)
"""

from __future__ import annotations

import datetime as dt
import html
import re


def _esc(s) -> str:
    return html.escape(str(s)) if s is not None else ""


# 끝 글자 받침 — 조사를 고르는 기준. 한글만 보면 'S&P 500'·'NASDAQ 100'처럼
# 숫자·영문으로 끝나는 지수명에 조사가 틀린다(500 → 오백, 100 → 백: 받침 ㄱ).
_DIGIT_JONG = {"1": 8, "2": 0, "3": 16, "4": 0, "5": 0, "6": 1, "7": 8, "8": 8, "9": 0}
_LATIN_JONG = {"L": 8, "M": 16, "N": 4, "R": 8}    # 엘·엠·엔·알 — 나머지 알파벳은 받침 없음


def _jong(word: str) -> int:
    """끝 글자 받침 번호(0 = 받침 없음, 8 = ㄹ). 숫자는 읽는 소리, 영문은 알파벳 이름으로."""
    w = (word or "").rstrip()
    if not w:
        return 0
    m = re.search(r"\d+$", w)
    if m:
        d = m.group(0).lstrip("0")
        if not d:
            return 21                              # 영
        if d.endswith("000"):
            return 4                               # 천·만
        if d.endswith("00"):
            return 1                               # 백
        if d.endswith("0"):
            return 17                              # 십
        return _DIGIT_JONG[d[-1]]
    c = w[-1]
    if c.isascii() and c.isalpha():
        return _LATIN_JONG.get(c.upper(), 0)
    o = ord(c)
    return (o - 0xAC00) % 28 if 0xAC00 <= o <= 0xD7A3 else 0


def _ga(word: str) -> str:
    """이/가 조사 — 받침 있으면 '이', 없으면 '가'."""
    if not word:
        return word
    return f"{word}이" if _jong(word) else f"{word}가"


def _reul(word: str) -> str:
    """을/를 조사만 반환 — 태그 뒤에 붙일 때 사용."""
    return "을" if _jong(word) else "를"


def _ida(word: str) -> str:
    """(이)다 — 받침 있으면 '이다'. regime 값이 바뀌어도 어미가 어긋나지 않게."""
    return "이다" if _jong(word) else "다"


def _eun(word: str) -> str:
    """은/는 조사만 반환. 테마명이 매주 바뀌어 고정하면 어긋난다."""
    return "은" if _jong(word) else "는"


def _wa(word: str) -> str:
    return "과" if _jong(word) else "와"


def _ro(word: str) -> str:
    return "으로" if _jong(word) not in (0, 8) else "로"


def build_lead(ctx: dict, polite: bool = False) -> str:
    """WEEKLY SYNTHESIS — 시장 한 문장 + 앞으로 할 마케팅 한 문장 (+ 출시 후보가 있을 때만).

    실무자가 이번 주에 정할 것(무엇을 밀까)에 바로 쓰이는 것만 싣는다. 국면 분포·
    상승률 1위·검색량·경쟁사는 뺐다 — 예전 문단은 하락장 시절 틀이 남아 +6.7% 주에
    '9개 쇠퇴·낙폭 최대'를 말했고, 국면을 확인하지 않고 '이미 과열'이라 썼다.

    polite=True면 경어체(앱 탭), 아니면 평서체(PDF·HTML 리포트)."""
    def _e(plain: str, formal: str) -> str:
        return formal if polite else plain

    out = []
    # 1) 시장 — 코스피·코스닥(리포트 주 금→금)과 순유입 상위 기초지수(KRX 공식 분류 주식형)
    mk = ctx.get("mkt_week") or {}
    ft = ctx.get("flow_index") or []
    idx = ", ".join(f"{k} <b>{v:+.1f}%</b>" for k, v in mk.items())
    if ft:
        flow = ("ETF 자금은 기초지수별로 "
                + (f"<b>{_esc(ft[0][0])}</b>(+{ft[0][1]:,.0f}억){_wa(ft[0][0])} "
                   f"<b>{_esc(ft[1][0])}</b>(+{ft[1][1]:,.0f}억)에"
                   if len(ft) > 1 else
                   f"<b>{_esc(ft[0][0])}</b>(+{ft[0][1]:,.0f}억)에")
                + f" 가장 많이 들어{_e('왔다', '왔습니다')}.")
        out.append(f"이번 주 {idx}{_e('였고', '였고')}, {flow}" if idx else f"이번 주 {flow}")
    elif idx:
        out.append(f"이번 주 {idx}{_e('였다', '였습니다')}.")

    # 2) 마케팅 — 후보 변화가 있으면 변화부터, 없으면 '지난주와 같은'
    cands = ctx.get("expansion") or []
    new, gone = ctx.get("exp_new") or [], ctx.get("exp_out") or []
    hurdle = ctx.get("aum_hurdle", 1000)
    if cands:
        names = "·".join(c["섹터"] for c in cands)
        top = cands[0]["kodex"]
        parts = []
        if new:
            nm = "·".join(new)
            parts.append(f"<b>{_esc(nm)}</b>{_ga(nm)[len(nm):]} 확산기에 들어와 새 후보가 "
                         + ("됐고" if gone else _e("됐다", "됐습니다")))
        if gone:
            nm = "·".join(gone)
            parts.append(f"<b>{_esc(nm)}</b>{_eun(nm)} 확산기를 벗어나 후보에서 "
                         + _e("빠졌다", "빠졌습니다"))
        if parts:
            out.append(", ".join(parts) + ".")
            lead = "마케팅 후보는 "
        else:
            lead = "마케팅 후보는 지난주와 같은 "
        out.append(f"{lead}<b>{_esc(names)}</b>이며, 거래대금이 가장 큰 "
                   f"<b>{_esc(top)}</b>{_ga(top)[len(top):]} 1순위{_e('다', '입니다')}.")
    else:
        out.append(f"확산기이면서 KODEX 상품 순자산이 {hurdle:,.0f}억을 넘는 섹터가 없어 "
                   f"이번 주 마케팅 후보는 {_e('없다', '없습니다')}.")

    # 3) 출시 — 검토 후보가 있을 때만
    go = ctx.get("niche_go") or []
    if go:
        nm = "·".join(g["가칭"] for g in go[:2])
        out.append(f"신규 출시 검토 후보는 <b>{_esc(nm)}</b>(가칭){_e('이다', '입니다')}.")
    return " ".join(out)


_CSS = """
:root{
  --paper:#fff; --ink:#171B22; --muted:#5C6572; --faint:#949DAA;
  --line:#E7EAEF; --line-strong:#CDD3DC;
  --navy:#1F3A6E; --brand:#1B4DE4; --brand-soft:#EAF0FD;
  --up:#C4362E; --down:#2C63B5;
  --keep:#2E7D5B; --watch:#B0801F; --cut:#2C63B5;
}
*{box-sizing:border-box;}
body{margin:0; background:#EEF0F3;}
.rpt{font-family:"Apple SD Gothic Neo","Pretendard","Malgun Gothic",system-ui,-apple-system,sans-serif;
  background:var(--paper); color:var(--ink); max-width:880px; margin:24px auto; padding:0 34px 44px;
  line-height:1.6; font-variant-numeric:tabular-nums; box-shadow:0 2px 16px rgba(20,30,55,.12);}
.rpt *{font-variant-numeric:tabular-nums;}
.brandbar{height:5px; background:var(--brand); margin:0 -34px 30px;}
.mast{display:flex; justify-content:space-between; align-items:flex-end; gap:24px;
  padding-bottom:14px; border-bottom:2.5px solid var(--navy);}
.eyebrow{font-size:10.5px; letter-spacing:.22em; font-weight:700; color:var(--brand); text-transform:uppercase;}
.mast h1{font-size:26px; font-weight:800; margin:5px 0 0; letter-spacing:-.01em;}
.mast-meta{text-align:right; font-size:11px; color:var(--muted); line-height:1.7; white-space:nowrap;}
.mast-meta b{color:var(--ink);}
.strip{margin:20px 0 6px;}
.strip-label{display:flex; justify-content:space-between; font-size:11px; color:var(--faint); margin-bottom:6px;}
.bar{display:flex; height:26px; border-radius:4px; overflow:hidden; border:1px solid var(--line);}
.bar span{display:flex; align-items:center; justify-content:center; font-size:10.5px; font-weight:700; color:#fff;}
.lead{margin:22px 0 4px; font-size:16px; line-height:1.72;}
.lead .hl{background:linear-gradient(transparent 62%, var(--brand-soft) 62%); font-weight:700;}
.lead b{font-weight:700;}
.sec{margin-top:32px;}
.sec-h{display:flex; align-items:baseline; gap:11px; padding-bottom:8px;
  border-bottom:1px solid var(--line-strong); margin-bottom:13px;}
.sec-no{font-size:12px; font-weight:800; color:var(--brand);}
.sec-t{font-size:16px; font-weight:800;}
.sec-tag{margin-left:auto; font-size:10.5px; color:var(--faint); text-transform:uppercase; font-weight:600;}
.sec p{font-size:13.5px; margin:0 0 11px; line-height:1.72;}
.sec p b{font-weight:700;} .u{color:var(--up); font-weight:700;} .d{color:var(--down); font-weight:700;}
table{width:100%; border-collapse:collapse; font-size:12.5px; margin:4px 0 2px;}
th{text-align:left; font-size:10.5px; color:var(--faint); font-weight:600; padding:5px 8px;
  border-bottom:1px solid var(--line-strong); text-transform:uppercase;}
td{padding:6px 8px; border-bottom:1px solid var(--line);}
td.num{text-align:right;} .up{color:var(--up); font-weight:700;} .down{color:var(--down); font-weight:700;}
.co-tag{display:inline-block; font-size:10px; font-weight:700; color:var(--navy);
  background:var(--brand-soft); border-radius:3px; padding:1px 6px; margin-right:6px;}
.blk-label{display:flex; align-items:center; gap:8px; font-size:12.5px; font-weight:700; margin:4px 0 9px;}
.blk-label i{font-style:normal; display:inline-flex; align-items:center; justify-content:center;
  width:19px; height:19px; border-radius:4px; font-size:10.5px; font-weight:800; color:#fff;}
.blk-a{background:var(--navy);} .blk-b{background:var(--brand);} .blk-c{background:var(--keep);}
.vd{display:inline-block; font-size:10.5px; font-weight:800; border-radius:20px; padding:3px 9px;
  color:#fff; white-space:nowrap; word-break:keep-all; line-height:1.35; text-align:center;}
.vd-keep{background:var(--keep);} .vd-watch{background:var(--watch);} .vd-cut{background:var(--cut);} .vd-na{background:#8A94A3;}
.rz{font-size:11.5px; color:var(--muted); line-height:1.5;}
.revtbl{table-layout:fixed;} .revtbl td{word-break:keep-all; overflow-wrap:break-word;}
.ph{font-size:11.5px; color:var(--muted); white-space:nowrap;}
.review-read{margin-top:10px; padding:11px 14px; background:var(--brand-soft); border-radius:7px;
  font-size:12.5px; line-height:1.65;}
.emerge{display:flex; gap:1px; background:var(--line); border:1px solid var(--line);
  border-radius:8px; overflow:hidden;}
.em-main{flex:1.6; background:#fff; padding:14px 16px;} .em-side{flex:1; background:#fff; padding:14px 16px;}
.em-sec{font-size:15px; font-weight:800;}
.em-badge{font-size:10px; font-weight:700; color:#fff; background:#4C6FC6; border-radius:20px;
  padding:2px 9px; margin-left:7px;}
.em-body,.es-v{font-size:12.5px; color:var(--muted); line-height:1.65; margin-top:6px;}
.es-k{font-size:10px; text-transform:uppercase; font-weight:700; color:var(--faint);}
.es-v b{color:var(--ink);}
.proposal{margin-top:6px; border:1px solid var(--line-strong); border-radius:9px; overflow:hidden;}
.prop-head{display:flex; justify-content:space-between; gap:16px; padding:15px 18px;
  background:var(--brand-soft); border-bottom:1px solid var(--line);}
.prop-kicker{font-size:10px; letter-spacing:.14em; text-transform:uppercase; font-weight:700; color:var(--brand);}
.prop-name{font-size:18px; font-weight:800; margin-top:4px;} .prop-name em{font-size:12px; font-weight:500;
  font-style:normal; color:var(--faint);}
.prop-timing{text-align:right; font-size:10.5px; color:var(--muted); line-height:1.6; max-width:250px;}
.prop-timing b{color:var(--up);}
.prop-grid{display:grid; grid-template-columns:repeat(3,1fr); gap:1px; background:var(--line);}
.prop-cell{background:#fff; padding:12px 16px;}
.pc-k{font-size:10px; text-transform:uppercase; color:var(--faint); font-weight:700;}
.pc-v{font-size:14px; font-weight:700; margin:4px 0 3px;}
.pc-d{font-size:11px; color:var(--muted); line-height:1.5;}
.prop-angle{padding:14px 18px; font-size:12.5px; line-height:1.7; border-top:1px solid var(--line);}
.prop-verify{display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:12px 18px;
  background:var(--brand-soft); border-top:1px solid var(--line);}
.pv-label{font-size:10.5px; font-weight:800; color:var(--brand); text-transform:uppercase;}
.prop-verify span:not(.pv-label){font-size:11.5px; color:var(--muted); background:#fff;
  border:1px solid var(--line); border-radius:20px; padding:3px 11px;}
.foot{margin-top:38px; padding-top:16px; border-top:1px solid var(--line-strong);
  font-size:11px; color:var(--faint); line-height:1.75;}
.foot .src{display:flex; flex-wrap:wrap; gap:6px 14px; margin-bottom:10px;}
.foot .src span{color:var(--muted);} .foot .src b{color:var(--ink);}
.foot .byline b{color:var(--brand);}
table.mini{width:100%;border-collapse:collapse;margin-top:12px;font-size:9.5pt}
table.mini th{text-align:left;font-weight:700;color:#5B6478;border-bottom:1.5px solid #1F3A6E;
  padding:5px 7px;font-size:8.5pt;letter-spacing:.04em}
table.mini td{padding:5px 7px;border-bottom:1px solid #EEF1F6;color:#141B2D}
table.mini .num{text-align:right}
p.note{font-size:8.5pt;color:#8A93A6;margin:6px 0 0;line-height:1.5}

@media print{
  body{background:#fff;}
  .rpt{box-shadow:none; margin:0; max-width:none; padding:0 12mm 12mm;}
  .brandbar{margin:0 -12mm 8mm;}
  .sec{break-inside:avoid;} .proposal,.emerge{break-inside:avoid;}
  @page{size:A4; margin:12mm;}
}
"""


def render_report(ctx: dict) -> str:
    """전체 리포트 HTML (독립 문서 — 다운로드 후 브라우저에서 인쇄→PDF)."""
    sc = ctx["stage_counts"]
    n = max(1, ctx["n_sectors"])
    segs = [("태동기", "#4C6FC6"), ("확산기", "#2E7D5B"), ("과열기", "#C4362E"), ("쇠퇴기", "#7A8595")]
    bar = "".join(
        f'<span style="width:{sc.get(s,0)/n*100:.1f}%;background:{c}">'
        f'{s[:2] + " " + str(sc.get(s,0)) if sc.get(s,0)/n > .10 else ""}</span>'
        for s, c in segs if sc.get(s, 0)
    )

    # 01 시장
    rows_mkt = ""
    for i in range(max(len(ctx["top_up"]), len(ctx["top_dn"]))):
        u = ctx["top_up"][i] if i < len(ctx["top_up"]) else None
        d = ctx["top_dn"][i] if i < len(ctx["top_dn"]) else None
        rows_mkt += (
            "<tr>"
            + (f'<td>{_esc(u[0])}</td><td class="num up">{u[1]:+.1f}%</td>' if u else "<td></td><td></td>")
            + (f'<td>{_esc(d[0])}</td><td class="num down">{d[1]:+.1f}%</td>' if d else "<td></td><td></td>")
            + "</tr>")

    # 02 경쟁
    rows_camp = "".join(
        f'<tr><td>{_esc(c["표기명"])}</td><td>{_esc(c["채널"])}</td><td class="num">{_esc(c["주차"])}</td></tr>'
        # 상한을 두지 않는다 — 집행 건수가 04 DiD 표와 맞아야 한다
        for c in ctx["campaigns"]) or '<tr><td colspan="3">감지된 이벤트 없음</td></tr>'

    # 03 경쟁사 진행 중 이벤트 — 마감 임박순
    _today = dt.date.today()

    def _dday(end: str) -> str:
        if not end:
            return "기간 미상"
        try:
            n = (dt.date.fromisoformat(end) - _today).days
        except ValueError:
            return "기간 미상"
        return f"D-{n}" if n >= 0 else "종료"

    rows_rival = "".join(
        f'<tr><td><span class="co-tag">{_esc(e["브랜드"])}</span>{_esc(e["제목"])}</td>'
        f'<td class="ph">{_esc(e["시작"] or "?")} ~ {_esc(e["종료"] or "?")}</td>'
        f'<td class="num" style="white-space:nowrap;">{_dday(e["종료"])}</td></tr>'
        for e in (ctx.get("rival_events") or [])[:10]
    ) or '<tr><td colspan="3">진행 중인 경쟁사 이벤트 없음</td></tr>'

    # 02 자금
    rows_flow = "".join(
        f'<tr><td>{_esc(nm)}</td><td class="num up">{v:+.2f}%</td></tr>'
        for nm, v in ctx["flow_top"][:6]) or '<tr><td colspan="2">데이터 없음</td></tr>'

    # 전체 상위만 실으면 KODEX 리포트에 경쟁사 상품만 뜬다. 'KODEX 것 중
    # 어디로 갔나'를 먼저, '시장 전체에서 어디로 갔나'를 참고로 붙인다.
    rows_flow_kodex = "".join(
        f'<tr><td>{_esc(nm)}</td><td class="num up">{v:+.2f}%</td></tr>'
        for nm, v in (ctx.get("flow_kodex") or [])[:5]
    ) or '<tr><td colspan="2">데이터 없음</td></tr>'

    # 04 DiD — 집행 중인 이벤트를 전부 싣는다. 대표 1건만 보여주면 '어떤 건
    # 통하고 어떤 건 아닌지'가 빠져, 이 섹션이 답해야 할 질문에 답이 안 된다.
    _all = ctx.get("did_all") or []
    if _all:
        _n_ok = sum(1 for r in _all if r.get("did") is not None)
        # 대표 1건의 계산 과정을 따로 빼면 그 한 건만 부각된다. Δ처치·Δ대조군을
        # 표의 열로 올려, 5건 모두 같은 층위에서 계산 과정까지 보이게 한다.
        _tr = "".join(
            f'<tr><td>{_esc(r["name"])}</td>'
            + (f'<td class="num">{r.get("n_run", 0)}주</td>'
               f'<td class="num">{r["dt"]:+.2f}</td>'
               f'<td class="num">{r["dc"]:+.2f}</td>'
               f'<td class="num"><b>{r["did"]:+.2f}</b></td>'
               f'<td class="num">{r["score"]:.0f}점</td>'
               f'<td>{_esc(r["verdict"])}</td>'
               if r.get("did") is not None else
               f'<td class="num">—</td>'
               f'<td colspan="5">{_esc(r.get("reason") or "측정 불가")}</td>')
            + '</tr>' for r in _all)
        did_html = (
            f'<p>이벤트가 자금을 실제로 움직였는지는 <b>DiD(이중차분)</b>로 시장 공통 효과를 '
            f'제거하고 본다. 집행 <b>{len(_all)}건</b> 중 <b>{_n_ok}건</b>을 측정했다. '
            f'한 주 값은 크게 출렁여 <b>집행 기간 평균</b>으로 판정하며, 이벤트 이전 이력이 '
            f'없거나(상장과 이벤트가 같은 주) 구성종목이 충분히 비슷한 경쟁 ETF가 없으면 '
            f'측정하지 않는다.</p>'
            '<table class="mini"><thead><tr><th>ETF</th><th class="num">집행</th>'
            '<th class="num">Δ처치</th><th class="num">Δ대조군</th>'
            '<th class="num">DiD</th><th class="num">점수</th><th>판정</th>'
            '</tr></thead><tbody>' + _tr + '</tbody></table>'
            '<p class="rz" style="margin-top:8px;">Δ는 집행 전 13주 평균 대비 유입강도 '
            '변화(%p)다. <b>DiD = Δ처치 − Δ대조군</b>이며, 양수면 같은 기간 경쟁 ETF보다 '
            '자금이 더 들어왔다는 뜻이다. 점수는 그 값이 해당 ETF의 평소보다 높은지 낮은지를 '
            '0~100으로 옮긴 값으로, 50점이 보통이고 73점보다 높아야 이벤트 효과가 있었다고 '
            '볼 만하다.</p>')
    else:
        did_html = ('<p>이번 주 측정 가능한 이벤트가 없다 — 이벤트 이전 이력이 부족하거나, '
                    '구성종목이 충분히 비슷한 경쟁 ETF가 없어 비교가 성립하지 않는다.</p>')

    # 05-A 현재 마케팅 점검
    vd_cls = {"지속": "vd-keep", "확대": "vd-keep", "지속·관찰": "vd-watch",
              "지속·신중": "vd-watch", "축소": "vd-cut", "판정 대상 아님": "vd-na"}

    def _rev_row(r: dict) -> str:
        v = r.get("개인강도")
        if v is None:
            flow, cls = "—", "ph"
        elif v >= 40:                       # 신규상장 첫 주 유입 왜곡
            flow, cls = "신규상장", "ph"
        else:
            flow, cls = f"{v:+.2f}%", ("up" if v > 0 else "down")
        name = r.get("표기명", "").replace("KODEX ", "")
        cls_vd = vd_cls.get(r.get("판정"), "vd-keep")
        # '지속·관찰'이 음절 중간에서 잘리지 않도록 가운뎃점 뒤에만 줄바꿈 기회를 준다
        verdict = _esc(r.get("판정")).replace("·", "·<wbr>")
        return (f'<tr><td>{_esc(name)}</td><td class="ph">{_esc(r.get("국면"))}</td>'
                f'<td class="num {cls}">{_esc(flow)}</td>'
                f'<td><span class="vd {cls_vd}">{verdict}</span></td>'
                f'<td class="rz">{_esc(r.get("근거"))}</td></tr>')

    rows_rev = "".join(_rev_row(r) for r in ctx["review"])

    # 05-B 확산기 섹터 마케팅 후보 — 필터 둘(확산기·순자산 하한), 거래대금 순
    _cands = ctx.get("expansion") or []
    _hurdle = ctx.get("aum_hurdle") or 1000
    _drop = " · ".join(f'{k} {len(v)}({"·".join(v)})'
                       for k, v in (ctx.get("expansion_dropped") or {}).items())

    def _tv(c):
        v = c.get("거래대금억")
        return f"{v:,.0f}억" if v is not None else "—"

    em_html = (f'<div class="blk-label"><i class="blk-b">B</i> 확산기 섹터 마케팅 후보 — '
               f'확산 {ctx.get("n_expanding", 0)}개 중 {len(_cands)}건 · 거래대금 순</div>')
    if _cands:
        _r = "".join(
            f'<tr><td>{i}</td><td><b>{_esc(c["섹터"])}</b></td><td>{_esc(c["kodex"])}</td>'
            f'<td class="num">{c["순자산억"]:,.0f}억</td><td class="num">{_tv(c)}</td>'
            f'<td>{"집행 중" if c["집행중"] else ""}</td></tr>'
            for i, c in enumerate(_cands, 1))
        em_html += (
            '<table class="mini"><thead><tr><th>순위</th><th>섹터</th><th>KODEX 상품</th>'
            '<th>순자산</th><th>거래대금(일평균)</th><th>비고</th></tr></thead>'
            f'<tbody>{_r}</tbody></table>')
    else:
        em_html += (f'<p class="note">확산기 섹터 중 KODEX 상품 순자산이 {_hurdle:,.0f}억을 '
                    f'넘는 곳이 없습니다.</p>')
    em_html += (f'<p class="note">후보는 ① 국면이 확산기이고 ② KODEX 상품 순자산이 {_hurdle:,.0f}억 '
                f'이상인 섹터다. 거래대금은 최근 20거래일 평균이며, 몇 건을 집행할지는 예산에 맞춰 정한다.'
                + (f' 제외 — {_esc(_drop)}.' if _drop else "") + '</p>')

    # 05-C 신규 출시 후보 — 태동·확산 섹터에서 '경쟁사엔 있고 KODEX엔 없는' 세부 테마
    _go = ctx.get("niche_go") or []
    _watch = ctx.get("niche_watch") or []
    _aff = ctx.get("niche_aff") or []
    _n_sec = len(ctx.get("niche_sectors") or {})
    chips = "".join(f"<span>{_esc(c)}</span>" for c in
                    ["추종 지수 존재 확인", "구성종목 선정", "분산요건 · 단일종목 상한", "보수 구조"])
    gap_html = (f'<div class="blk-label" style="margin-top:20px;"><i class="blk-c">C</i> '
                f'신규 ETF 출시 후보 — 태동·확산 {_n_sec}개 섹터 · KODEX에 없는 세부 테마 '
                f'{ctx.get("n_niche", 0)}건 중 출시 검토 {len(_go)}건</div>')
    for gp in _go:
        _near = gp["최근접KODEX"].split(" · ") if gp.get("최근접KODEX") else ["없음", "—"]
        _rate = f' (규모의 {gp["유입률"]:.0%})' if gp["유입억"] > 0 else ""
        gap_html += (
            f'<div class="proposal"><div class="prop-head"><div>'
            f'<div class="prop-kicker">{_esc(gp["섹터"])} · {_esc(gp["국면"])}</div>'
            f'<div class="prop-name">{_esc(gp["가칭"])} <em>(가칭)</em></div></div>'
            f'<div class="prop-timing">출시 판정 <b>{_esc(gp["판정"])}</b><br>'
            f'{_esc(gp["근거"])}</div></div>'
            f'<div class="prop-grid">'
            f'<div class="prop-cell"><div class="pc-k">시장 규모</div>'
            f'<div class="pc-v">{gp["시장규모억"]:,.0f}억</div>'
            f'<div class="pc-d">경쟁 {len(gp["상품"])}종이 모은 순자산 합계</div></div>'
            f'<div class="prop-cell"><div class="pc-k">최근 13주 순유입</div>'
            f'<div class="pc-v">{gp["유입억"]:+,.0f}억</div>'
            f'<div class="pc-d">지금도 돈이 들어오는가{_esc(_rate)}</div></div>'
            f'<div class="prop-cell"><div class="pc-k">가장 가까운 KODEX</div>'
            f'<div class="pc-v">{_esc(_near[1] if len(_near) > 1 else "—")}</div>'
            f'<div class="pc-d">{_esc(_near[0])}</div></div></div>'
            f'<div class="prop-angle"><b>경쟁 상품 —</b> '
            + _esc(" / ".join(f'{x["종목명"]} {x["순자산억"]:,.0f}억' for x in gp["상품"][:5]))
            + f'</div><div class="prop-verify"><span class="pv-label">담당자 검증 필요</span>{chips}</div></div>')
    if not _go:
        gap_html += '<p class="note">이번 주는 출시 기준을 넘는 세부 테마가 없다.</p>'
    gap_html += (
        '<p class="note">태동·확산 섹터의 경쟁 상품 중 KODEX 어느 상품과도 구성종목이 70% 이상 '
        '겹치지 않는 것을 세부 테마로 묶고, 시장 규모 3,000억 이상 + 최근 13주 순유입 플러스'
        '(또는 1,000억 이상 + 13주 순유입이 규모의 30% 이상)인 곳만 올린다.'
        + (" 관찰(규모는 되나 자금 유입 없음) — " + _esc(" · ".join(
            f'{w["가칭"].replace("KODEX ", "")}({w["섹터"]}) {w["시장규모억"]:,.0f}억'
            for w in _watch)) + "." if _watch else "")
        + (" 계열 보유(삼성액티브자산운용 KoAct가 같은 테마 운용 — 겹침 70% 이상이면 제외) — "
           + _esc(" · ".join(f'{a["가칭"].replace("KODEX ", "")}({a["섹터"]}) {a["시장규모억"]:,.0f}억 ↔ '
                             f'{a["계열상품"]} {a["계열순자산억"]:,.0f}억' for a in _aff)) + "."
           if _aff else "")
        + (f' 보류 {ctx.get("n_niche_hold", 0)}건(시장 규모 작음).' if ctx.get("n_niche_hold") else "")
        + '</p>')

    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>KODEX 주간 마케팅 리포트 — {_esc(ctx['week'])}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{_CSS}</style></head><body>
<div class="rpt">
  <div class="brandbar"></div>
  <div class="mast">
    <div><div class="eyebrow">KODEX ETF · Marketing Intelligence</div><h1>주간 마케팅 리포트</h1></div>
    <div class="mast-meta">{_esc(ctx['week'])} · <b>발행 {_esc(ctx['issued'])}</b><br>
      데이터 기준 {_esc(ctx['asof'])}<br>
      KODEX 라인업 <b>{ctx['n_kodex']}종</b> · 점유율 상위 10개 브랜드 모니터링</div>
  </div>

  <div class="strip">
    <div class="strip-label"><span>{ctx['n_sectors']}개 섹터 국면 분포 (상대강도 국면)</span>
      <span>{_esc(ctx['regime'])}</span></div>
    <div class="bar">{bar}</div>
  </div>

  <p class="lead">{build_lead(ctx)}</p>

  <div class="sec"><div class="sec-h"><span class="sec-no">01</span><span class="sec-t">시장 국면</span>
    <span class="sec-tag">Signal Board · KRX</span></div>
    <p>섹터별 상대강도로 보면 이번 주는 <b>{_esc(ctx['regime'])}</b>{_ida(ctx['regime'])}.
      태동 국면은 <b>{_esc(ctx['emerging_names'] or '없음')}</b>, 확산 국면은
      <b>{_esc(ctx['expanding_names'] or '없음')}</b>이다.</p>
    <table><thead><tr><th>상위</th><th class="num">주간</th><th>하위</th><th class="num">주간</th></tr></thead>
      <tbody>{rows_mkt}</tbody></table>
  </div>

  <div class="sec"><div class="sec-h"><span class="sec-no">02</span><span class="sec-t">자금 흐름</span>
    <span class="sec-tag">순유입 · KRX</span></div>
    <p><b>유입강도 = 주간 순유입 ÷ 직전 주 순자산 × 100</b>. 순유입은 상장좌수 증감 ×
      NAV로, 설정·환매를 통해 실제 들어오고 나간 돈이다.</p>
    <table><thead><tr><th>KODEX 유입강도 상위</th><th class="num">강도</th></tr></thead>
      <tbody>{rows_flow_kodex}</tbody></table>
    <table style="margin-top:10px;"><thead><tr><th>전체 ETF 유입강도 상위</th>
      <th class="num">강도</th></tr></thead>
      <tbody>{rows_flow}</tbody></table>
  </div>

  <div class="sec"><div class="sec-h"><span class="sec-no">03</span><span class="sec-t">이벤트 집행 현황</span>
    <span class="sec-tag">Channels · Live</span></div>
    <table><thead><tr><th>KODEX 집행 이벤트</th><th>채널</th><th class="num">집행 주차</th></tr></thead>
      <tbody>{rows_camp}</tbody></table>
    <table style="margin-top:14px;"><thead><tr><th>경쟁사 진행 중 이벤트</th><th>기간</th>
      <th class="num" style="white-space:nowrap;">마감</th></tr></thead><tbody>{rows_rival}</tbody></table>
  </div>

  <div class="sec"><div class="sec-h"><span class="sec-no">04</span><span class="sec-t">이벤트 효과 — DiD</span>
    <span class="sec-tag">이중차분 · 인과추정</span></div>{did_html}
  </div>

  <div class="sec"><div class="sec-h"><span class="sec-no">05</span><span class="sec-t">다음 주 액션</span>
    <span class="sec-tag">현재 마케팅 · 국면 근거</span></div>
    <div class="blk-label"><i class="blk-a">A</i> 현재 마케팅 점검 — 국면·자금 근거로 지속·확대·축소</div>
    <table class="revtbl"><colgroup><col style="width:22%"><col style="width:13%">
      <col style="width:10%"><col style="width:17%"><col></colgroup>
      <thead><tr><th>집행 중 ETF</th><th>테마 국면</th><th class="num">개인 자금</th>
      <th>판정</th><th>근거</th></tr></thead><tbody>{rows_rev}</tbody></table>
    <div class="review-read">{_esc(ctx['review_read'])}</div>
    <div style="margin-top:20px;">{em_html}</div>
    {gap_html}
  </div>

  <div class="foot">
    <div class="src"><span><b>데이터</b> 시세·수급 KRX</span><span>검색량 네이버 데이터랩</span>
      <span>뉴스 구글 뉴스 RSS</span><span>채널 공식 홈페이지·유튜브·네이버 블로그 RSS</span></div>
    <div class="byline">생성 · <b>KODEX 마케팅 AI Agent</b> — 규칙 엔진 자동 브리핑</div>
    <div style="margin-top:8px;">내부 마케팅 분석용 자료입니다. 국면별 액션은 데이터 신호 기반 제안이며,
      테마의 순환/구조 성격과 추종 지수·규제 요건 등 출시 가능성은 담당자 검증이 필요합니다.
      투자 권유 자료가 아닙니다.</div>
  </div>
</div></body></html>"""
