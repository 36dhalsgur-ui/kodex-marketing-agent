#!/usr/bin/env bash
# 주간 데이터 갱신 — 4개 배치 실행 → data/*.json 변경분만 커밋·푸시
#
# GitHub Actions와 macOS launchd가 이 스크립트 하나를 공유한다.
# 두 곳에 로직을 복사하면 반드시 한쪽만 고쳐지고 갈라진다.
#
# 필요: KRX_API_KEY (openapi.krx.co.kr 인증키) — weekly_batch·etf_batch
#       channel_batch는 키 없이 동작한다.
#
# 사용:
#   scripts/run_weekly.sh          # 실행 + 커밋 + 푸시
#   NO_PUSH=1 scripts/run_weekly.sh  # 커밋까지만 (푸시 안 함)

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

# launchd는 PATH가 최소('/usr/bin:/bin:...')라 Homebrew·Framework 파이썬이 빠진다.
# PATH에 기대지 말고 배치에 필요한 패키지가 실제로 있는 인터프리터를 고른다.
resolve_python() {
    local cands=("${PYTHON_BIN:-}" python3
        /Library/Frameworks/Python.framework/Versions/Current/bin/python3
        /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3)
    for c in "${cands[@]}"; do
        [ -n "$c" ] || continue
        if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import pandas, requests' >/dev/null 2>&1; then
            echo "$c"; return 0
        fi
    done
    return 1
}
PY="$(resolve_python)" || {
    echo "✗ pandas·requests가 설치된 python3을 찾지 못했습니다." >&2
    exit 1
}
log() { printf '[%s] %s\n' "$(date '+%m-%d %H:%M:%S')" "$*"; }

if [ -z "${KRX_API_KEY:-}" ]; then
    log "✗ KRX_API_KEY 환경변수가 없습니다 — KRX 배치를 돌릴 수 없습니다."
    exit 1
fi

# 시작 전에 원격을 먼저 받는다. 로컬이 실패한 주에 Actions 백업이 대신 올리면,
# 로컬은 뒤처진 채로 다음 주 커밋을 쌓아 이력이 갈라진다. 그 뒤로는 push가 매주
# 거부되고 로컬 결과가 계속 버려진다(실측 2026-09-26 ~ 10-10, 3주 연속).
if [ -z "${NO_PUSH:-}" ]; then
    if git pull -q --rebase --autostash; then
        log "✓ 원격 동기화"
    else
        git rebase --abort 2>/dev/null
        log "! 원격 동기화 실패 — 계속 진행하고 push 단계에서 다시 맞춘다"
    fi
fi

log "주간 배치 시작 (python: $PY)"
failed=()
for s in weekly_batch etf_batch channel_batch sector_universe; do
    log "▶ $s"
    # 로그인 시각·만료 시각 줄에는 계정 흔적이 남아 로그에서 지운다.
    # 파이프를 쓰면 종료코드가 grep 것이 되므로 PIPESTATUS로 파이썬 결과를 본다.
    "$PY" "scripts/$s.py" 2>&1 | grep -v "로그인 시간\|만료 시간\|로그인 ID"
    if [ "${PIPESTATUS[0]}" -ne 0 ]; then
        log "  ✗ $s 실패"
        failed+=("$s")
    else
        log "  ✓ $s"
    fi
done

# 주차별 보관 — 분석 주차를 과거로 골랐을 때 그 주의 채널 보드·유튜브 목록을 띄운다.
# (signal_board는 weekly_batch가 직접 data/signal_board_history.json에 보관한다)
"$PY" scripts/channel_history.py || log "  ! 채널 주차별 보관 실패"

# 산출물이 실제로 최신 주를 담았는지 확인 — 배치가 조용히 옛 주를 남기는 것을 잡는다.
# signal_board만 보면 부족하다. 화면의 '분석 주차'는 etf_flows가 결정하므로
# weekly_batch만 성공하고 etf_batch가 실패하면 날짜가 어긋난 채 갱신된 것처럼 보인다
# (실측 2026-08-07: KIS 타임아웃으로 etf_batch가 죽어 보드가 7월 5주에 멈춤).
if ! "$PY" - <<'PYEOF'
import json, sys
from datetime import date, timedelta
from pathlib import Path

today = date.today() - timedelta(days=1)   # 오늘 시세는 아직 미공개 — krx_api.trading_dates와 같은 기준
last_fri = today - timedelta(days=(today.weekday() - 4) % 7)
if today.weekday() < 4:
    last_fri = today - timedelta(days=today.weekday() + 3)

stale = []
# 금요일 종가가 실제로 들어갔나 — 공개 전이면 목요일 종가로 대신 계산된다
_fc = Path("data/cache/krx_api/idx_krx_dd_trd") / f"{last_fri:%Y%m%d}.json"
if not (_fc.exists() and json.loads(_fc.read_text())):
    print(f"  ! {last_fri} 시세 없음 — 휴장일이 아니면 KRX 미공개(목요일 종가로 계산됨)")
sb = Path("data/signal_board.json")
if sb.exists():
    board = json.loads(sb.read_text())
    got = (board.get("주간구간") or "").split("~")[-1].strip()
    print(f"  {'✓' if got == last_fri.isoformat() else '!'} signal_board 종료일 "
          f"{got or '없음'} (기대 {last_fri})")
    if got != last_fri.isoformat():
        stale.append("signal_board")
    miss = [r["섹터"] for r in board.get("board", [])
            if r.get("군") != "해외" and not r.get("구성종목수")]
    if miss:
        print(f"  ! 수급 미수집 {len(miss)}개: {', '.join(miss)}")
else:
    stale.append("signal_board(없음)")

ef = Path("data/etf_flows.json")
if ef.exists():
    weeks = json.loads(ef.read_text()).get("weeks") or []
    got_w = weeks[-1] if weeks else ""
    want_w = f"{last_fri.month}월 {(last_fri.day - 1) // 7 + 1}주"
    print(f"  {'✓' if got_w == want_w else '!'} etf_flows 마지막 주차 "
          f"{got_w or '없음'} (기대 {want_w})")
    if got_w != want_w:
        stale.append("etf_flows")
else:
    stale.append("etf_flows(없음)")

if stale:
    print(f"  ✗ 최신 주가 아닙니다: {', '.join(stale)}")
    sys.exit(1)
PYEOF
then
    failed+=("날짜검증")
fi

# 커밋 주체는 환경변수로 고정한다. 예전에는 commit에만 -c user.name을 붙여서, push가
# 거부돼 원격 위에 다시 얹는 단계(git pull --rebase)는 주체 없이 돌다가 GitHub 러너에서
# 'empty ident name'으로 실패했다(실측 2026-10-24 — 수집은 다 됐는데 push 못 해 한 주가
# 통째로 빠짐). 로컬 맥은 전역 설정이 있어 드러나지 않았다.
export GIT_AUTHOR_NAME="kodex-batch" GIT_AUTHOR_EMAIL="batch@users.noreply.github.com"
export GIT_COMMITTER_NAME="kodex-batch" GIT_COMMITTER_EMAIL="batch@users.noreply.github.com"

if ! git diff --quiet -- data/ || [ -n "$(git status --porcelain -- data/)" ]; then
    git add data/
    git commit -q -m "데이터: 주간 배치 자동 갱신 ($(date '+%Y-%m-%d'))${failed:+ — 실패: ${failed[*]}}"
    log "✓ 커밋 완료"
    if [ -z "${NO_PUSH:-}" ]; then
        if git push -q; then
            log "✓ 푸시 완료 — Streamlit이 자동 재배포합니다"
        # 배치가 도는 두어 시간 사이 다른 쪽이 먼저 올렸을 수 있다. 원격 위에 다시
        # 얹고 한 번 더 시도한다. 데이터가 겹치면 방금 만든 이쪽을 남긴다 — rebase에서
        # 'theirs'는 다시 얹히는 커밋(=이번 배치 결과)이다.
        elif git pull -q --rebase -X theirs && git push -q; then
            log "✓ 푸시 완료 (원격 변경분 위에 다시 얹음) — Streamlit이 자동 재배포합니다"
        else
            git rebase --abort 2>/dev/null
            # 예전 문구는 '인증 확인 필요'였지만 실제 원인은 이력 갈라짐이었다.
            # 원인을 단정하지 않고 확인 방법을 남긴다.
            log "✗ 푸시 실패 — 원격과 이력이 갈라졌거나 인증 문제. 'git status'·'git log origin/main..'로 확인"
            exit 1
        fi
    fi
else
    log "· 변경된 데이터 없음 — 커밋 생략"
fi

if [ ${#failed[@]} -gt 0 ]; then
    log "✗ 실패한 배치: ${failed[*]}"
    exit 1
fi
log "주간 배치 완료"
