"""공동 분석(T-08, #35) 지식 DB 패치 제안: 로컬 검증과 읽기용 diff.

제안만 만든다. prompts/knowledge/에는 절대 쓰지 않는다(적용은 neon이 확인 후 별도 이슈로).
"""

import difflib
import json
import re

ITEM_KEYS = ("id", "name", "description", "source", "status")  # prompts/test_knowledge.py 항목 계약
ITEM_ID = re.compile(r"^[a-z][a-z0-9_]*$")
STATUS = "co_analysis"


def _file_name(name, files):
    """'hook_triggers' 또는 'hook_triggers.json' → 실제 파일 이름, 없으면 None. 경로 문자는 받지 않는다."""
    if not isinstance(name, str) or "/" in name or "\\" in name:
        return None
    name = name if name.endswith(".json") else name + ".json"
    return name if name in files else None


def validate_entries(raw_entries, files, ref_id):
    """Claude 제안 → (valid, dropped). files = {파일 이름: 지식 JSON}.

    valid 항목: {file, op, item(dict), reason}. status·source는 여기서 고정값으로 채운다.
    dropped 항목: {entry, reason(한국어)}.
    """
    valid, dropped, added = [], [], set()
    for raw in raw_entries:
        def drop(why):
            dropped.append({"entry": raw, "reason": why})

        fname = _file_name(raw.get("file"), files)
        if fname is None:
            drop(f"없는 지식 파일: {raw.get('file')!r}")
            continue
        op = raw.get("op")
        if op not in ("add", "update"):
            drop(f"알 수 없는 op: {op!r}")
            continue
        item = raw.get("item_json", raw.get("item"))
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except json.JSONDecodeError as e:
                drop(f"item_json이 JSON이 아님: {e.msg}")
                continue
        if not isinstance(item, dict):
            drop("item이 JSON 객체가 아님")
            continue
        item = dict(item, status=STATUS, source=f"co-analysis {ref_id}")
        missing = [k for k in ITEM_KEYS if not (isinstance(item.get(k), str) and item[k].strip())]
        if missing:
            drop(f"필수 키 누락/빈 값: {', '.join(missing)}")
            continue
        if not ITEM_ID.match(item["id"]):
            drop(f"id 형식 오류(영문 소문자·숫자·_): {item['id']!r}")
            continue
        existing = {i.get("id") for i in files[fname].get("items", [])}
        key = (fname, item["id"])
        if op == "add" and (item["id"] in existing or key in added):
            drop(f"add인데 이미 있는 id: {fname} {item['id']}")
            continue
        if op == "update" and item["id"] not in existing:
            drop(f"update인데 없는 id: {fname} {item['id']}")
            continue
        added.add(key)
        valid.append({"file": fname, "op": op, "item": item, "reason": str(raw.get("reason", ""))})
    return valid, dropped


def _lines(obj):
    if obj is None:
        return []
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True).splitlines()


def render_diff(patch, files):
    """패치 제안을 항목별 before/after unified diff로. 적용하지 않는다."""
    out = [f"지식 DB 패치 제안 ({patch.get('ref_id', '')}) — 적용 안 됨, 검토용"]
    entries = patch.get("entries", [])
    if not entries:
        out.append("(제안 항목 없음)")
    for n, e in enumerate(entries, 1):
        items = files.get(e["file"], {}).get("items", [])
        before = next((i for i in items if i.get("id") == e["item"]["id"]), None)
        out.append("")
        out.append(f"[{n}] {e['op']} {e['file']} :: {e['item']['id']}")
        if e.get("reason"):
            out.append(f"    이유: {e['reason']}")
        diff = difflib.unified_diff(_lines(before), _lines(e["item"]), lineterm="",
                                    fromfile=f"before/{e['file']}#{e['item']['id']}" if before else "before/(없음)",
                                    tofile=f"after/{e['file']}#{e['item']['id']}")
        out.extend(diff)
    for d in patch.get("dropped", []):
        out.append(f"(버림) {d['reason']}")
    return "\n".join(out)
