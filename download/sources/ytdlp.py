"""롱폼 URL -> yt-dlp로 mp4·자막·info JSON을 media/downloads/<video id>/ 에 저장."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Optional

from .common import ROOT_DIR, Result, make_candidate

SOURCE = "ytdlp"
DOWNLOAD_DIR = ROOT_DIR / "media" / "downloads"
_ID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([0-9A-Za-z_-]{11})")


def video_id(url: str) -> Optional[str]:
    m = _ID.search(url)
    return m.group(1) if m else None


def build_command(url: str, out_dir: Path) -> List[str]:
    """순수 함수: 실행할 yt-dlp 명령 목록."""
    return ["yt-dlp", "--no-playlist",
            "-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b", "--merge-output-format", "mp4",
            "--write-subs", "--write-auto-subs", "--sub-langs", "ko.*,en.*", "--convert-subs", "srt",
            "--write-info-json", "-o", str(Path(out_dir) / "%(id)s.%(ext)s"), url]


def parse_info(info: dict, url: str = "") -> dict:
    vid = info.get("id", "")
    subs = sorted(set(info.get("subtitles", {})) | set(info.get("automatic_captions", {})))
    return make_candidate(SOURCE, info.get("title", vid), info.get("webpage_url") or url, key=vid or url, raw={
        "video_id": vid, "uploader": info.get("uploader"), "duration": info.get("duration"),
        "view_count": info.get("view_count"), "upload_date": info.get("upload_date"), "subtitle_langs": subs})


def collect(url: str = "", root: Optional[Path] = None, run: Callable = subprocess.run,
            which: Callable = shutil.which, **_) -> Result:
    if not url:
        return [], "URL 없음"
    if not which("yt-dlp"):
        return [], "yt-dlp 미설치"
    vid = video_id(url)
    out_dir = Path(root or DOWNLOAD_DIR) / (vid or "unknown")
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = run(build_command(url, out_dir), capture_output=True, text=True)
    if proc.returncode != 0:
        return [], f"yt-dlp 실패 (코드 {proc.returncode})"
    infos = sorted(out_dir.glob("*.info.json"))
    if not infos:
        return [], "info JSON 없음"
    return [parse_info(json.loads(infos[0].read_text(encoding="utf-8")), url)], None
