"""소재군 순환 점검(T-100, DEC-071 ④ "소재는 골고루").

계정별 최근 영상의 소재군을 세고, 다음 소재로 덜 쓴 소재군을 추천한다(맥락 안내, 강제 아님).
소재군 출처: 01_script.json의 "topic_group"(새 영상) → 없으면 learning/topic_log.tsv(소급 기록).
A·B 짝(_B 폴더)은 한 소재로 센다.

사용: python src/topic_rotation.py [계정] [--last N]
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GROUPS = ["생활·청소", "뷰티", "음식", "테크", "기업·인물 사건", "육아", "반려동물", "패션",
          "건강", "연예", "역사", "사회", "자동차", "기타"]
CARD_GROUPS = [g for g in GROUPS if (ROOT / "learning/categories" / f"{g}.md").exists()]


def _log() -> dict:
    p = ROOT / "learning/topic_log.tsv"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return {(r["계정"], r["폴더"]): r["소재군"] for r in csv.DictReader(f, delimiter="\t")}


def history(account: str) -> list:
    log = _log()
    out = []
    for d in sorted((ROOT / "output" / account).glob("*/")):
        if d.name.endswith("_B"):
            continue
        g = None
        s = d / "01_script.json"
        if s.exists():
            try:
                g = json.loads(s.read_text(encoding="utf-8")).get("topic_group")
            except (ValueError, OSError):
                g = None
        out.append((d.name, g or log.get((account, d.name)) or "미기록"))
    return out


def report(account: str, last: int = 6) -> str:
    h = history(account)[-last:]
    c = Counter(g for _, g in h)
    lines = [f"[{account}] 최근 {len(h)}편 소재군: " + ", ".join(f"{g} {n}" for g, n in c.most_common())]
    unused = [g for g in CARD_GROUPS if c[g] == 0]
    least = sorted(CARD_GROUPS, key=lambda g: (c[g], CARD_GROUPS.index(g)))
    lines.append("  다음 후보(카드 있는 소재군 중 덜 쓴 순): " + ", ".join((unused or least)[:4]))
    if h and len(h) >= 2 and h[-1][1] == h[-2][1]:
        lines.append(f"  주의: 바로 앞 2편이 같은 소재군({h[-1][1]}) — 다음은 다른 소재군 권장")
    return "\n".join(lines)


if __name__ == "__main__":
    args = sys.argv[1:]
    last = 6
    if "--last" in args:
        i = args.index("--last"); last = int(args[i + 1]); del args[i:i + 2]
    accts = args or sorted(p.name for p in (ROOT / "output").iterdir() if p.is_dir())
    print("\n".join(report(a, last) for a in accts))
