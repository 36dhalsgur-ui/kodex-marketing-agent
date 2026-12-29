"""채널 모니터링 주차별 보관 — 분석 주차를 과거로 고르면 그 주의 채널 보드를 띄운다.

실행:
  python scripts/channel_history.py           # 이번 주 channel_board.json을 보관 (주간 배치가 호출)
  python scripts/channel_history.py --backfill  # git 이력에서 지난 주들을 채운다 (1회)

산출:
  data/channel_board_history.json  {"weeks": {"12월 4주": <channel_board와 같은 구조>}}
  data/youtube_archive.json        {"brands": {브랜드: [영상]}} — 수집된 적 있는 영상 전부

채널 보드(배너·이벤트 게시판)는 그 시점 화면을 긁은 것이라 다시 만들 수 없다.
그래서 재계산이 아니라 '그 주 배치가 실제로 본 것'을 그대로 보관한다. 유튜브는
RSS가 채널당 최근 15개만 주므로, 지난 주들을 보려면 그때 받은 목록을 모아 둬야 한다.
"""

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import data as D  # noqa: E402

CH = ROOT / "data" / "channel_board.json"
CH_HIST = ROOT / "data" / "channel_board_history.json"
YT = ROOT / "data" / "youtube_cache.json"
YT_ARCH = ROOT / "data" / "youtube_archive.json"


def week_of(asof: str) -> str:
    """수집일 → 그 주차 라벨. 월~금 수집은 그 주, 토·일 배치는 막 끝난 주(월~금)를 본 것이다.
    그 주 금요일 이후에 모은 것을 그 주로 치면 앞 주를 볼 때 미래 데이터가 섞인다."""
    d = date.fromisoformat(asof[:10])
    fri = d + timedelta(days=4 - d.weekday()) if d.weekday() <= 4 else d - timedelta(days=d.weekday() - 4)
    return D.week_label_of(fri.isoformat())


def _git_versions(rel: str) -> list[tuple[str, str]]:
    """[(커밋일 YYYY-MM-DD, 해시)] — 오래된 순."""
    out = subprocess.run(["git", "log", "--reverse", "--format=%ad %h", "--date=short", "--", rel],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [tuple(l.split()) for l in out.splitlines() if l.strip()]


def _git_show(h: str, rel: str) -> dict:
    try:
        return json.loads(subprocess.run(["git", "show", f"{h}:{rel}"], cwd=ROOT,
                                         capture_output=True, text=True, check=True).stdout)
    except Exception:
        return {}


def merge_youtube(arch: dict, brands: dict) -> int:
    n = 0
    for b, vids in (brands or {}).items():
        have = {v.get("url") for v in arch.setdefault(b, [])}
        for v in vids or []:
            if v.get("url") and v["url"] not in have:
                arch[b].append(v)
                have.add(v["url"])
                n += 1
    for b in arch:
        arch[b].sort(key=lambda v: v.get("published", ""), reverse=True)
    return n


def load(p: Path, default: dict) -> dict:
    try:
        return json.loads(p.read_text()) if p.exists() else default
    except Exception:
        return default


def archive_current() -> None:
    hist = load(CH_HIST, {"weeks": {}})
    ch = load(CH, {})
    if ch.get("asof"):
        hist.setdefault("weeks", {})[week_of(ch["asof"])] = ch
        CH_HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1))
    arch = load(YT_ARCH, {"brands": {}})
    n = merge_youtube(arch.setdefault("brands", {}), load(YT, {}).get("brands", {}))
    YT_ARCH.write_text(json.dumps(arch, ensure_ascii=False, indent=1))
    print(f"[보관] 채널 {week_of(ch.get('asof', '')) if ch.get('asof') else '—'} · 유튜브 신규 {n}건")


def backfill() -> None:
    hist = load(CH_HIST, {"weeks": {}})
    weeks = hist.setdefault("weeks", {})
    n = 0
    # 같은 주에 여러 번 돌았으면 마지막 것이 그 주의 결과다 — 오래된 순으로 덮어쓴다
    for d, h in _git_versions("data/channel_board.json"):
        snap = _git_show(h, "data/channel_board.json")
        if snap.get("brands"):
            weeks[week_of(snap.get("asof") or d)] = snap
            n += 1
    CH_HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1))
    arch = load(YT_ARCH, {"brands": {}})
    m = 0
    for d, h in _git_versions("data/youtube_cache.json"):
        m += merge_youtube(arch.setdefault("brands", {}), _git_show(h, "data/youtube_cache.json").get("brands", {}))
    m += merge_youtube(arch["brands"], load(YT, {}).get("brands", {}))
    YT_ARCH.write_text(json.dumps(arch, ensure_ascii=False, indent=1))
    print(f"[백필] 채널 스냅샷 {n}개 → {len(weeks)}주 · 유튜브 {m}건")
    print("  " + ", ".join(sorted(weeks, key=lambda w: next(
        (s.get('asof') for s in [weeks[w]]), ""))))


if __name__ == "__main__":
    backfill() if "--backfill" in sys.argv else archive_current()
