"""analyze/ 공통 도구: 설정(config/analysis.json), 원자적 쓰기, 외부 명령 실행, 지연 import 확인, 경로 표기."""

import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "analysis.schema.json"
CONFIG_PATH = ROOT / "config" / "analysis.json"
INSTALL_HINT = "pip install -r analyze/requirements.txt"


class ToolError(RuntimeError):
    """외부 도구 실행 실패. 메시지에 stderr 끝부분을 담는다."""


def settings(section=None):
    """config/analysis.json 기본값 (전체 또는 한 섹션). 값을 고르는 곳은 setting()."""
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return data if section is None else data.get(section, {})


def setting(section, key, given=None, env=None):
    """우선순위: 인자(CLI 옵션) > 환경변수 > config/analysis.json. section=None이면 최상위 키."""
    if given is not None:
        return given
    if env and os.environ.get(env):
        return os.environ[env]
    return (settings() if section is None else settings(section)).get(key)


def has_module(name):
    """패키지를 import하지 않고 설치 여부만 확인한다 (무거운 torch 등은 실행 때만 로드)."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def missing_modules(*names):
    return [n for n in names if not has_module(n)]


def run_cmd(args, timeout=None):
    """명령을 실행하고 stdout(bytes)을 돌려준다. 실패하면 ToolError."""
    try:
        proc = subprocess.run([str(a) for a in args], capture_output=True, timeout=timeout)
    except FileNotFoundError as e:
        raise ToolError(f"실행 파일 없음: {args[0]}") from e
    except subprocess.TimeoutExpired as e:
        raise ToolError(f"시간 초과({timeout}s): {args[0]}") from e
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-5:]
        raise ToolError(f"{Path(str(args[0])).name} 실패(code {proc.returncode}): " + " | ".join(tail))
    return proc.stdout


def atomic_write_text(path, text):
    """같은 폴더의 임시 파일에 쓴 뒤 os.replace로 바꿔 끼운다 (중간 상태가 남지 않음)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def atomic_write_json(path, data):
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def rel(path):
    """저장소 안 경로는 루트 기준 상대경로(POSIX), 밖이면 절대경로로 적는다."""
    p = Path(path).resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def resolve_device(device=None):
    """'cuda'/'cpu' 결정. 지정값 > ANALYZE_DEVICE > config device > torch.cuda 확인 순서."""
    device = setting(None, "device", device, "ANALYZE_DEVICE")
    if device:
        return device
    try:
        import torch  # 무거운 import: 실제 실행 경로에서만 호출된다
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def round_s(x, nd=2):
    return round(float(x), nd)
