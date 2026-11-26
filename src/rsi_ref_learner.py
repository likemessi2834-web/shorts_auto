"""RSI v1 레퍼런스 학습(Loop B) — shorts-ref-learner (API).

사용:
  .venv/bin/python src/rsi_ref_learner.py --video-id eVrAfWRMrlo     # learning/evidence/T-106/ana50.json 또는 DB 제목·설명에서 대본을 찾음
  .venv/bin/python src/rsi_ref_learner.py --text-file 대본.txt --title "제목" --views 1234567
  [--apply]  붙이면 Merge 결과를 문서에 반영(없으면 제안만 patch_log.md에 기록)

Merge 프로토콜(references/02_merge_protocol.md)을 코드로 지킨다:
 1) Append 금지·Merge 우선: 이미 있는 훅 공식이면 02_hook_bank_50.md의 그 공식 verified_count만 +1.
 2) 기존 규칙과 반대면 지우지 않고 patch_log에 '[예외 조건]' 분기 제안으로 남긴다.
 3) structures/*.md 전문 예시는 최대 3편 — 자동 교체하지 않고 제안만 남긴다.
 새 공식(NEW)도 바로 추가하지 않고 제안으로 남긴다(같은 꼴이 쌓이면 사람이 승인).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rsi_llm as L  # noqa: E402

ROOT = L.ROOT
HOOK_BANK = ROOT / ".claude/skills/shorts-director/common/02_hook_bank_50.md"
PATCH_LOG = ROOT / "patch_log.md"
STRUCT_DIR = ROOT / ".claude/skills/shorts-director/structures"
INCUBATOR = STRUCT_DIR / "00_incubator.md"
PROMOTE_AT = 3
STRUCTURES = sorted(p.stem for p in STRUCT_DIR.glob("[0-9][0-9]_*.md") if not p.stem.startswith("00_"))
S = {"type": "string"}

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["applicable", "structure", "hook", "proof_and_rehook", "tone_and_ending", "wildcard_cheatkey",
                 "matched_hook_formula", "conflicts_with_rule", "full_example_candidate", "incubate"],
    "properties": {
        "applicable": {"type": "string", "enum": ["APPLICABLE", "INCUBATE", "SCRIPT_NOT_APPLICABLE"]},
        "structure": {"type": "string", "enum": STRUCTURES + ["NONE"]},
        "hook": {"type": "object", "additionalProperties": False, "required": ["first_sentence", "first_screen", "trigger"],
                 "properties": {"first_sentence": S, "first_screen": S, "trigger": S}},
        "proof_and_rehook": {"type": "object", "additionalProperties": False, "required": ["proof", "rehook_points"],
                             "properties": {"proof": S, "rehook_points": {"type": "array", "items": S}}},
        "tone_and_ending": {"type": "object", "additionalProperties": False, "required": ["tone", "ending_cta"],
                            "properties": {"tone": S, "ending_cta": S}},
        "wildcard_cheatkey": S,
        "matched_hook_formula": {"type": "string", "enum": [f"공식 {i}" for i in range(1, 21)] + ["NEW"]},
        "conflicts_with_rule": S,
        "full_example_candidate": {"type": "boolean"},
        "incubate": {"type": "object", "additionalProperties": False,
                     "required": ["pattern_name", "core_flow_3", "matches_existing"],
                     "description": "applicable=INCUBATE일 때만 채움(아니면 빈 값). matches_existing: 인큐베이터 표의 같은 패턴명, 없으면 NEW",
                     "properties": {"pattern_name": S, "core_flow_3": {"type": "array", "items": S},
                                    "matches_existing": S}},
    },
}


def find_text(video_id: str) -> Dict[str, Any]:
    ana = ROOT / "learning/evidence/T-106/ana50.json"
    if ana.is_file():
        for v in json.loads(ana.read_text(encoding="utf-8")):
            if v["id"] == video_id:
                return {"title": v["title"], "views": v["views"], "outlier": v.get("out"), "text": v["text"]}
    con = sqlite3.connect(f"file:{ROOT / 'data/shorts_db.sqlite'}?mode=ro", uri=True)
    r = con.execute("SELECT title, view_count, outlier_ratio, description FROM reference_shorts WHERE video_id=?",
                    (video_id,)).fetchone()
    if not r:
        raise SystemExit(f"대본을 찾지 못함: {video_id} (--text-file로 넣어 주세요)")
    return {"title": r[0], "views": r[1], "outlier": r[2], "text": r[3] or ""}


def bump(formula: str) -> bool:
    m = re.search(r"\d+", formula or "")
    if not m:
        return False
    text = HOOK_BANK.read_text(encoding="utf-8")
    pat = re.compile(r"(`\[공식 " + m.group() + r"\]`.*?\(`verified_count: )(\d+)(`\))")
    if not pat.search(text):
        return False
    text = pat.sub(lambda x: f"{x.group(1)}{int(x.group(2)) + 1}{x.group(3)}", text, count=1)
    tmp = HOOK_BANK.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(HOOK_BANK)
    return True


def _rows():
    text = INCUBATOR.read_text(encoding="utf-8")
    head, _, body = text.partition("<!-- incubator-rows -->")
    rows = []
    for line in body.splitlines():
        if line.startswith("| ") and not line.startswith("| 패턴명"):
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) >= 4:
                rows.append({"name": c[0], "flow": c[1], "count": int(c[2]) if c[2].isdigit() else 0, "urls": c[3]})
    return head, rows


def _save_rows(head, rows):
    lines = ["| 패턴명 | 핵심 전개 3줄 | verified_count | 예시 URL |", "|---|---|---|---|"]
    lines += [f"| {r['name']} | {r['flow']} | {r['count']} | {r['urls']} |" for r in rows]
    tmp = INCUBATOR.with_suffix(".tmp")
    tmp.write_text(head + "<!-- incubator-rows -->\n" + "\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(INCUBATOR)


def incubate(inc: Dict[str, Any], url: str) -> Dict[str, Any]:
    """00_incubator.md에 기록(같은 패턴이면 verified_count +1, 같은 URL은 한 번만). 승격 대상이면 그 줄을 돌려준다."""
    head, rows = _rows()
    name = (inc["matches_existing"] if inc["matches_existing"] not in ("", "NEW") else inc["pattern_name"]).strip()
    row = next((r for r in rows if r["name"] == name), None)
    if row is None:
        row = {"name": name, "flow": " / ".join(inc["core_flow_3"][:3]), "count": 0, "urls": ""}
        rows.append(row)
    urls = [u for u in row["urls"].split(", ") if u]
    if url not in urls and not row["flow"].startswith("승격됨"):
        row["count"] += 1
        if len(urls) < 3:
            urls.append(url)
    row["urls"] = ", ".join(urls)
    _save_rows(head, rows)
    return row


def promote(row: Dict[str, Any]) -> str:
    """verified_count >= 3: structures/06_<이름>.md(다음 빈 번호)를 API로 다른 구조와 같은 틀로 만든다."""
    used = {int(p.name[:2]) for p in STRUCT_DIR.glob("[0-9][0-9]_*.md")}
    n = next(i for i in range(6, 100) if i not in used)
    slug = re.sub(r"[^0-9A-Za-z가-힣]+", "_", row["name"]).strip("_")[:40]
    path = STRUCT_DIR / f"{n:02d}_{slug}.md"
    tmpl = (STRUCT_DIR / "03_tutorial_howto.md").read_text(encoding="utf-8")
    sys_p = L.skill_text("shorts-ref-learner", "references/02_merge_protocol.md")
    md = L.call_json(sys_p, f"인큐베이터 패턴을 정식 구조 문서로 승격한다. 아래 '틀 예시'와 같은 절 구성(목표 지표·핵심 심리 트리거·고정 말투·비트 시트·적용 레퍼런스 가이드)으로, "
                     f"패턴 정보에 있는 것만 써라(지어내지 말 것, 모르면 '검증 필요').\n패턴: {json.dumps(row, ensure_ascii=False)}\n\n틀 예시:\n{tmpl}",
                     {"type": "object", "additionalProperties": False, "required": ["markdown"],
                      "properties": {"markdown": {"type": "string"}}})["markdown"]
    path.write_text(f"# 구조 {n:02d}: {row['name']} (인큐베이터 승격, verified_count {row['count']})\n\n" + md.split("\n", 1)[-1], encoding="utf-8")
    head, rows = _rows()
    for r in rows:
        if r["name"] == row["name"]:
            r["flow"] = f"승격됨 → {path.name}"
    _save_rows(head, rows)
    return path.name


def already_merged(key: str) -> bool:
    return PATCH_LOG.is_file() and f"[merged:{key}]" in PATCH_LOG.read_text(encoding="utf-8")


def log(lines):
    text = PATCH_LOG.read_text(encoding="utf-8") if PATCH_LOG.is_file() else "# RSI Patch Log\n"
    tmp = PATCH_LOG.with_suffix(".tmp")
    tmp.write_text(text.rstrip() + "\n\n---\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(PATCH_LOG)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video-id")
    ap.add_argument("--text-file")
    ap.add_argument("--title", default="")
    ap.add_argument("--views", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.video_id:
        ref = find_text(a.video_id)
    elif a.text_file:
        ref = {"title": a.title, "views": a.views, "outlier": None, "text": Path(a.text_file).read_text(encoding="utf-8")}
    else:
        raise SystemExit("--video-id 또는 --text-file 필요")
    sys_p = L.skill_text("shorts-ref-learner", "references/01_extraction_schema_70_30.md", "references/02_merge_protocol.md")
    sys_p += "\n\n===== 현재 훅 뱅크(02_hook_bank_50.md) =====\n" + HOOK_BANK.read_text(encoding="utf-8")
    sys_p += "\n\n===== 현재 인큐베이터(00_incubator.md) =====\n" + INCUBATOR.read_text(encoding="utf-8")
    sys_p += f"\n\n현재 정식 구조: {STRUCTURES}"
    user = (f"레퍼런스: {a.video_id or a.text_file} | 제목: {ref['title']} | 조회수: {ref['views']} | 이상치 점수: {ref['outlier']}\n"
            f"대본(자동 자막):\n{ref['text']}\n\n화면은 볼 수 없으니 화면 항목은 대본에서 드러나는 것만 적고, 모르면 '확인 안 됨'.")
    res = L.call_json(sys_p, user, SCHEMA)
    day = dt.date.today().isoformat()
    lines = [f"## ref-learner {day} — {a.video_id or a.text_file} ({ref['title']})",
             f"- 판정: {res['applicable']} · 구조: {res['structure']} · 훅 공식: {res['matched_hook_formula']}"]
    url = f"https://www.youtube.com/shorts/{a.video_id}" if a.video_id else str(a.text_file)
    if res["applicable"] == "INCUBATE":
        inc = res["incubate"]
        if a.apply:
            row = incubate(inc, url)
            lines.append(f"- 인큐베이터 기록: {row['name']} verified_count {row['count']} ({row['urls']})")
            if row["count"] >= PROMOTE_AT and not row["flow"].startswith("승격됨"):
                lines.append(f"- 정식 승격: structures/{promote(row)} (verified_count {row['count']} ≥ {PROMOTE_AT})")
        else:
            lines.append(f"- 인큐베이터 제안(--apply 시 기록): {inc['pattern_name']} — {' / '.join(inc['core_flow_3'])}")
    if res["applicable"] == "APPLICABLE":
        key = a.video_id or Path(a.text_file).stem
        if res["matched_hook_formula"] != "NEW" and a.apply and already_merged(key):
            lines.append(f"- Merge 건너뜀: {key}는 이미 반영됨(같은 영상 두 번 +1 금지)")
        elif res["matched_hook_formula"] != "NEW" and a.apply:
            ok = bump(res["matched_hook_formula"])
            lines.append(f"- Merge: {res['matched_hook_formula']} verified_count +1 " + ("반영" if ok else "실패(공식 못 찾음)")
                         + (f" [merged:{key}]" if ok else ""))
        elif res["matched_hook_formula"] != "NEW":
            lines.append(f"- Merge 제안: {res['matched_hook_formula']} verified_count +1 (--apply 시 반영)")
        else:
            lines.append(f"- 새 훅 제안(바로 추가 안 함): \"{res['hook']['first_sentence']}\" — 트리거 {res['hook']['trigger']}")
        if res["conflicts_with_rule"].strip() and res["conflicts_with_rule"].strip().upper() != "NONE":
            lines.append(f"- [예외 조건 분기 제안] {res['conflicts_with_rule']}")
        if res["full_example_candidate"]:
            lines.append(f"- 전문 예시 후보({res['structure']}): 이상치 점수 {ref['outlier']} — 최대 3편 규칙, 교체는 사람 승인")
        lines.append(f"- 와일드카드: {res['wildcard_cheatkey']}")
    out = ROOT / "temp" / "rsi_ref" / f"{a.video_id or Path(a.text_file).stem}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    lines.append(f"- 분석 리포트 JSON: `{out.relative_to(ROOT)}`")
    log(lines)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
