"""소재 인박스 저장소: media/inbox.json (git 제외). id 기준 중복 제거, 원자적 쓰기."""
import json
import os
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from sources.common import ROOT_DIR, now_iso

INBOX_PATH = ROOT_DIR / "media" / "inbox.json"


def load(path: Optional[Path] = None) -> dict:
    p = Path(path or INBOX_PATH)
    if not p.exists():
        return {"version": 1, "updated": None, "items": []}
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("items", [])
    return data


def _atomic_write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def merge(candidates: List[dict], path: Optional[Path] = None) -> Tuple[int, int]:
    """후보를 합친다. 이미 있는 id는 건너뛴다(여러 번 실행해도 같은 결과). (추가 수, 중복 수)."""
    p = Path(path or INBOX_PATH)
    data = load(p)
    seen = {it["id"] for it in data["items"]}
    added = dup = 0
    for c in candidates:
        if c["id"] in seen:
            dup += 1
            continue
        seen.add(c["id"])
        data["items"].append(c)
        added += 1
    if added:
        data["updated"] = now_iso()
        _atomic_write(p, data)
    return added, dup
