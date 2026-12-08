"""네이버 크리에이터 어드바이저 / YouTube Studio 리서치: 공개 API가 없어 붙여넣은 텍스트·CSV를 가져온다."""
import csv
import io
import re
from pathlib import Path
from typing import List

from .common import Result, make_candidate

SOURCE = "creator_advisor"
_HEADERS = ("키워드", "검색어", "keyword", "query", "title", "제목", "주제")
_BULLET = re.compile(r"^\s*(?:\d{1,3}(?:\s*[.)위]\s*|\s+)|[-*•·▪●]\s*)")
_METRIC = re.compile(r"\s+([+\-]?\d[\d,.]*\s*%?)$")
_NOISE = re.compile(r"^(?:(?:순위|키워드|검색어|인기|급상승|더보기|전체|[\d,.]+)\s*)+$")


def parse_text(text: str) -> List[dict]:
    """한 줄에 키워드 하나. 앞의 순번/불릿, 끝의 수치(검색량·증감률)는 떼어 raw에 둔다."""
    out, seen = [], set()
    for line in text.splitlines():
        line = _BULLET.sub("", line.strip())
        if not line or _NOISE.match(line):
            continue
        metric = None
        m = _METRIC.search(line)
        if m and len(line) > len(m.group(0)):
            metric, line = m.group(1).strip(), line[: m.start()].strip()
        if line in seen:
            continue
        seen.add(line)
        out.append(make_candidate(SOURCE, line, keywords=[line], key=line, raw={"metric": metric}))
    return out


def parse_csv(text: str) -> List[dict]:
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        return []
    head = [h.strip().lower() for h in rows[0]]
    col = next((i for i, h in enumerate(head) if h in _HEADERS), None)
    body = rows[1:] if col is not None else rows
    col = col or 0
    lines = [r[col].strip() for r in body if len(r) > col and r[col].strip()]
    return parse_text("\n".join(lines))


def import_file(path) -> Result:
    p = Path(path)
    if not p.exists():
        return [], f"파일 없음: {p}"
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    cands = parse_csv(text) if p.suffix.lower() == ".csv" else parse_text(text)
    return (cands, None) if cands else ([], "가져올 키워드가 없음")


def collect(**_) -> Result:
    return [], "수동 가져오기 전용 (import-advisor FILE 사용)"
