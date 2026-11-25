"""RSI v1 비동기 개선 루프(Loop B) — shorts-rsi-optimizer.

사용:  .venv/bin/python src/rsi_optimizer.py [--draft-patch]
1) data/shorts_db.sqlite performance_metrics에서 age_h >= 48인 영상의 최신 행만 읽는다(DB는 읽기만, 수정·초기화 없음).
2) 진단 매트릭스(references/01_metric_diagnosis_matrix.md)로 영상마다 원인을 코드로 분류한다(추측 없이 지표 숫자로만).
3) 같은 원인 3편 미만 → WATCHLIST, 3편 이상(또는 성공 돌파) → 패치 제안.
   --draft-patch면 API(shorts-rsi-optimizer 스킬)가 대상 파일의 변경 Diff 초안을 쓴다. 파일에 직접 적용하지 않는다
   (적용은 회귀 테스트 뒤 사람 승인, references/02_safe_patch_rules.md).
4) 결과를 patch_log.md에 날짜 블록으로 기록한다(같은 날 다시 돌리면 그 블록만 바꿔 씀 — 멱등).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "shorts_db.sqlite"
PATCH_LOG = ROOT / "patch_log.md"
MIN_AGE_H = 48
MIN_REPEAT = 3

CAUSES = {
    "HOOK_FAIL": ("계속 시청함 < 55% → 1~3초 훅 실패 또는 첫 화면 AI 양산형 티",
                  ["scripts/gate1_rule_check.py", ".claude/skills/shorts-director/common/02_hook_bank_50.md"]),
    "MIDROLL_DROP": ("계속 시청함 ≥ 65%인데 조회수 2,000 미만 → 중반 리후킹 실패·호흡 늘어짐",
                     [".claude/skills/shorts-qa-critic/references/01_hard_kill_switches.md"]),
    "LOW_AROUSAL": ("조회수 1,000+인데 좋아요 < 0.5%·댓글 0 → 저각성 소재 또는 감정선·CTA 부재",
                    [".claude/skills/shorts-scout/references/02_proof_and_arousal_gate.md"]),
    "SUPPRESSED": ("조회수 50 미만 → 중복 콘텐츠 억제·메타데이터 문제", ["(중복 업로드·원본 소스 재사용 점검)"]),
    "POSITIVE": ("계속 시청함 ≥ 70% AND 조회수 1만+ → 자체 채널 성공 패턴",
                 [".claude/skills/shorts-director/structures/ (골드 예시 역수입)"]),
}


def latest_rows() -> List[Dict[str, Any]]:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)  # 읽기 전용
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT p.* FROM performance_metrics p JOIN (SELECT prod_id, MAX(checked_at) m FROM performance_metrics "
        "WHERE age_h >= ? GROUP BY prod_id) l ON p.prod_id = l.prod_id AND p.checked_at = l.m "
        "WHERE p.age_h >= ? ORDER BY p.prod_id", (MIN_AGE_H, MIN_AGE_H)).fetchall()
    con.close()
    uniq = {}
    for r in rows:  # 같은 시각에 두 번 수집된 행은 id가 큰(나중) 것 하나만
        if r["prod_id"] not in uniq or r["id"] > uniq[r["prod_id"]]["id"]:
            uniq[r["prod_id"]] = dict(r)
    return list(uniq.values())


def diagnose(r: Dict[str, Any]) -> List[str]:
    v, vp = r.get("views") or 0, r.get("viewed_pct")
    likes, com = r.get("likes") or 0, r.get("comments") or 0
    out = []
    if vp is not None and vp >= 70 and v >= 10000:
        return ["POSITIVE"]
    if v < 50:
        out.append("SUPPRESSED")
    if vp is not None and vp < 55:
        out.append("HOOK_FAIL")
    if vp is not None and vp >= 65 and v < 2000:
        out.append("MIDROLL_DROP")
    if v >= 1000 and v and likes / v < 0.005 and com == 0:
        out.append("LOW_AROUSAL")
    return out


PATCH_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["target_file", "diff", "regression_note"],
                "properties": {"target_file": {"type": "string"}, "diff": {"type": "string"},
                               "regression_note": {"type": "string"}}}


def draft_patch(cause: str, ids: List[str]) -> Dict[str, Any]:
    import rsi_llm as L

    why, targets = CAUSES[cause]
    t0 = targets[0]
    cur = (ROOT / t0).read_text(encoding="utf-8") if (ROOT / t0).is_file() else "(파일 아님)"
    scripts = []
    for pid in ids[:5]:
        hit = list((ROOT / "output").glob(f"*/{pid}/01_script.json"))
        if hit:
            s = json.loads(hit[0].read_text(encoding="utf-8"))
            scripts.append({"prod_id": pid, "title": s.get("upload_short_title"),
                            "narration": s.get("clean_tts_text") or s.get("full_narration")})
    sys_p = L.skill_text("shorts-rsi-optimizer", "references/01_metric_diagnosis_matrix.md",
                         "references/02_safe_patch_rules.md")
    user = (f"원인: {cause} — {why}\n근거 영상 {len(ids)}편: {ids}\n근거 대본:\n{json.dumps(scripts, ensure_ascii=False, indent=1)}\n\n"
            f"패치 대상 파일 {t0} 현재 내용:\n{cur}\n\n"
            "이 원인을 막는 최소 변경 unified diff 초안을 써라. 과거 성공 대본을 FAIL시키지 않는지 regression_note에 적어라. "
            "근거 대본에서 실제로 반복된 꼴만 규칙으로 만들고, 지어내지 마라.")
    return L.call_json(sys_p, user, PATCH_SCHEMA)


def write_log(block: str, day: str) -> None:
    text = PATCH_LOG.read_text(encoding="utf-8") if PATCH_LOG.is_file() else "# RSI Patch Log\n"
    start, end = f"<!-- rsi-optimizer {day} -->", f"<!-- /rsi-optimizer {day} -->"
    body = f"{start}\n{block.rstrip()}\n{end}"
    if start in text:
        text = re.sub(re.escape(start) + r".*?" + re.escape(end), lambda _: body, text, flags=re.S)
    else:
        text = text.rstrip() + "\n\n---\n\n" + body + "\n"
    tmp = PATCH_LOG.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(PATCH_LOG)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft-patch", action="store_true", help="3회 누적 원인에 대해 API로 Diff 초안 작성(적용은 안 함)")
    a = ap.parse_args()
    rows = latest_rows()
    by: Dict[str, List[str]] = defaultdict(list)
    for r in rows:
        for c in diagnose(r):
            by[c].append(r["prod_id"])
    day = dt.date.today().isoformat()
    lines = [f"## 진단 {day} — rsi-optimizer (age_h ≥ {MIN_AGE_H}, 표본 {len(rows)}편)", ""]
    drafts = {}
    for c, (why, targets) in CAUSES.items():
        ids = by.get(c, [])
        if not ids:
            continue
        status = "PATCH_PROPOSAL" if (len(ids) >= MIN_REPEAT or c == "POSITIVE") else "WATCHLIST"
        lines.append(f"- **{c}** {len(ids)}편 → `{status}` | {why} | 대상: {', '.join(targets)}")
        lines.append(f"  - 근거 영상 ID: {', '.join(ids[:10])}{' …' if len(ids) > 10 else ''}")
        if status == "PATCH_PROPOSAL" and a.draft_patch and c != "SUPPRESSED":
            d = draft_patch(c, ids)
            dpath = ROOT / "temp" / "rsi_patches" / f"{day}_{c}.json"
            dpath.parent.mkdir(parents=True, exist_ok=True)
            dpath.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            drafts[c] = str(dpath.relative_to(ROOT))
            lines.append(f"  - Diff 초안(미적용, 회귀 테스트·승인 후 적용): `{drafts[c]}`")
    if len(lines) == 2:
        lines.append("- 진단할 신호 없음")
    lines.append("- 적용한 패치: 없음(제안만). 적용 시 [날짜 | 근거 영상 ID 3개 | 수정 파일 | 변경 전/후 Diff]를 이 파일에 추가하고 커밋.")
    write_log("\n".join(lines), day)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
