"""media/index.json 저장소: 읽기, 스키마 검증, 원자적 쓰기 (T-05, #32).

모든 쓰기는 전체 데이터를 스키마로 검증한 뒤 임시 파일 + os.replace로 바꿔 끼운다.
경로 규칙의 정본은 docs/production.md §5·§6.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "schemas"
DEFAULT_INDEX = ROOT / "media" / "index.json"

# 파일·폴더 이름으로 쓰는 값은 경로를 벗어나지 못하게 제한한다.
CHOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
BAD_NAME_CHARS = ("/", "\\", "\0")


class JobError(ValueError):
    """job 상태 머신 규칙 위반 (잘못된 전이, 없는 job·요소, 잘못된 입력)."""


_validators: Dict[str, Draft202012Validator] = {}


def validator(name: str) -> Draft202012Validator:
    if name not in _validators:
        schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
        _validators[name] = Draft202012Validator(schema, format_checker=FormatChecker())
    return _validators[name]


def validate(name: str, data: Any) -> None:
    """schemas/<name>.schema.json으로 검증. 어기면 첫 오류 경로와 함께 JobError."""
    errs = sorted(validator(name).iter_errors(data), key=lambda e: list(e.absolute_path))
    if errs:
        where = "/".join(str(p) for p in errs[0].absolute_path) or "(root)"
        raise JobError(f"{name} 스키마 위반 {len(errs)}건, 첫 오류 {where}: {errs[0].message}")


def index_path(index: Optional[Path] = None) -> Path:
    return Path(index) if index else DEFAULT_INDEX


def media_root(index: Optional[Path] = None) -> Path:
    """job 폴더(media/<job id>/)의 부모 = index.json이 있는 폴더."""
    return index_path(index).parent


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, data: Any) -> None:
    """같은 폴더의 임시 파일에 쓴 뒤 os.replace. 실패하면 임시 파일을 지운다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)  # mkstemp는 0600
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def load_index(index: Optional[Path] = None) -> Dict[str, Any]:
    return read_json(index_path(index), default={})


def save_index(data: Dict[str, Any], index: Optional[Path] = None) -> None:
    validate("job", data)
    write_json_atomic(index_path(index), data)


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def check_name(kind: str, name: str) -> str:
    """요소 이름처럼 폴더 이름이 되는 값 검사."""
    if not isinstance(name, str) or not name.strip() or name != name.strip() \
            or name.startswith(".") or any(c in name for c in BAD_NAME_CHARS):
        raise JobError(f"{kind} 이름이 올바르지 않음: {name!r}")
    return name


def check_choice(choice: Any, what: str = "후보") -> Dict[str, str]:
    """{"id", "label"} 후보. id는 후보 파일 이름(candidates/<id>.<확장자>)이 된다."""
    if not isinstance(choice, dict) or set(choice) != {"id", "label"}:
        raise JobError(f"{what}는 {{'id', 'label'}} 형식이어야 함: {choice!r}")
    if not isinstance(choice["id"], str) or not CHOICE_ID_RE.match(choice["id"]):
        raise JobError(f"{what} id는 영문·숫자·_·- 만 쓴다: {choice['id']!r}")
    if not isinstance(choice["label"], str) or not choice["label"].strip():
        raise JobError(f"{what} label이 비어 있음")
    return {"id": choice["id"], "label": choice["label"]}
