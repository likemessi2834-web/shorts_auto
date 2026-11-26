"""아직 못 잰 요소 사이 관계(taxonomy 9-11 RX-) 대기열 — 모든 기기 세션 시작 때 하나씩 처리(T-105).

표준 라이브러리만 쓴다(Windows·Mac·클라우드 공통, SessionStart 훅에서 부름).
  python src/rx_next.py --brief                  대기 수와 다음 항목 한 줄(훅이 세션 시작 때 출력)
  python src/rx_next.py --show RX-07             그 항목 절차 전체
  python src/rx_next.py --claim RX-07 --device 이름   맡기(바로 커밋·푸시해 다른 기기와 겹치지 않게)
  python src/rx_next.py --done RX-07 --result "FD-0060 상위=비교 p=0.41"
  python src/rx_next.py --release RX-07          못 끝냈을 때 되돌리기
  python src/rx_next.py --test <결과.tsv> <열이름>   상위 vs 비교(같은 소재군 안 섞기) p값
진행 중으로 3일 넘게 남은 항목은 다시 대기로 본다. 절차 공통 부분은 docs/rsi_loop.md '못 잰 관계 자동 처리'.
"""
import csv
import datetime as dt
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
Q = ROOT / "learning" / "evidence" / "RX" / "queue.tsv"
COLS = ["id", "관계", "재는 법", "기록할 것", "상태", "기기", "시작", "끝", "결과"]


def load():
    with Q.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def save(rows):
    tmp = Q.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(Q)


def pending(rows):
    today = dt.date.today()
    out = []
    for r in rows:
        if r["상태"] == "대기":
            out.append(r)
        elif r["상태"] == "진행" and r["시작"]:
            try:
                if (today - dt.date.fromisoformat(r["시작"])).days > 3:
                    out.append(r)
            except ValueError:
                out.append(r)
    return out


def test(path, col, n=2000, seed=7):
    random.seed(seed)
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if r.get("grp") in ("상위", "비교") and r.get(col) not in (None, "")]
    by = {}
    for r in rows:
        by.setdefault(r.get("cat") or "-", []).append((r["grp"], float(r[col])))
    T = [v for l in by.values() for g, v in l if g == "상위"]
    C = [v for l in by.values() for g, v in l if g == "비교"]
    if len(T) < 10 or len(C) < 10:
        print(f"표본 부족: 상위 {len(T)} · 비교 {len(C)} (각 10편 이상 필요)")
        return
    obs = statistics.median(T) - statistics.median(C)
    hit = 0
    for _ in range(n):
        t, c = [], []
        for l in by.values():
            labs = [g for g, _ in l]
            random.shuffle(labs)
            for g, (_, v) in zip(labs, l):
                (t if g == "상위" else c).append(v)
        if abs(statistics.median(t) - statistics.median(c)) >= abs(obs):
            hit += 1
    p = hit / n
    print(f"{col}: 상위 중앙 {statistics.median(T):.3f}(n{len(T)}) · 비교 중앙 {statistics.median(C):.3f}(n{len(C)}) · p={p:.3f}"
          + ("  ← 규칙 후보(사용자에게 DEC 제안)" if p < 0.05 else "  (차이 없음 → 맥락 안내로만)"))


def main(a):
    if "--test" in a:
        i = a.index("--test")
        return test(a[i + 1], a[i + 2])
    rows = load()
    if "--brief" in a:
        p = pending(rows)
        done = sum(r["상태"] == "완료" for r in rows)
        if not p:
            print(f"[RX 대기열] 남은 관계 없음 (완료 {done}/{len(rows)})")
            return
        r = p[0]
        print(f"[RX 대기열] 아직 못 잰 관계 {len(p)}개 남음(완료 {done}/{len(rows)}). 이번 세션에서 백그라운드로 1개 처리: "
              f"{r['id']} {r['관계']} — `python src/rx_next.py --show {r['id']}` → 절차는 docs/rsi_loop.md '못 잰 관계 자동 처리'. "
              f"사용자 요청을 먼저 처리하고, 이 일은 사용자 작업을 막지 않게 하위 에이전트로 돌린다.")
        return
    def find(rid):
        for r in rows:
            if r["id"] == rid:
                return r
        sys.exit(f"없는 항목: {rid}")
    if "--show" in a:
        r = find(a[a.index("--show") + 1])
        for c in COLS:
            print(f"{c}: {r[c]}")
        return
    if "--claim" in a:
        r = find(a[a.index("--claim") + 1])
        r.update({"상태": "진행", "기기": a[a.index("--device") + 1] if "--device" in a else "", "시작": str(dt.date.today())})
    elif "--done" in a:
        r = find(a[a.index("--done") + 1])
        r.update({"상태": "완료", "끝": str(dt.date.today()), "결과": a[a.index("--result") + 1] if "--result" in a else ""})
    elif "--release" in a:
        r = find(a[a.index("--release") + 1])
        r.update({"상태": "대기", "기기": "", "시작": ""})
    else:
        print(__doc__)
        return
    save(rows)
    print(f"{r['id']} → {r['상태']}")


if __name__ == "__main__":
    main(sys.argv[1:])
