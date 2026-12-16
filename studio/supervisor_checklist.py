"""감독 에이전트 체크리스트 (#129). studio가 가진 버전 붙은 파일 하나, 바꾸는 길은 승인(approve) 하나뿐.

저장 위치: media/supervisor/checklist.json (media = index.json이 있는 폴더)
  {"version": N, "updated_at": …, "stages": {stage: [{"id", "text", "source"}...]},
   "changelog": [{"version", "at", "by", "proposal_id", "change"}...]}
- 파일이 없으면 DEFAULT(아래, docs/01·05 핵심 규칙에서 뽑음, 단계당 8개 이하)를 version 1로 돌려준다. 읽기는 파일을 만들지 않는다.
- 바꾸기: apply_change()만 — supervisor_rsi.approve()가 부른다(HTTP: POST /supervisor/proposals/{id}/approve).
  매번 version +1, changelog 한 줄. 직접 고치는 HTTP 경로는 없다.
- prompts/·docs/(잠금) 정본은 여기서 고치지 않는다. 그쪽 제안은 supervisor_rsi가 'neon 전달' 항목으로 남긴다.
"""
from __future__ import annotations

import copy
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notes  # noqa: E402
from job_store import JobError, media_root, now, read_json, write_json_atomic  # noqa: E402

MAX_ITEMS, MAX_ITEM_TEXT = 8, 300
D01, D05 = "docs/01", "docs/05"

_C = lambda text, source: {"text": text, "source": source}  # noqa: E731
DEFAULT_ITEMS: Dict[str, List[Dict[str, str]]] = {
    "inbox": [
        _C("소재가 채널 컨셉(channels.json)과 맞고 직전 시청자 80%가 좋아할 범위인가", f"{D01} §1 일관성 80% 룰"),
        _C("소재 출처(데이터랩·크리에이터 어드바이저 캡처·URL·직접 입력)가 기록되어 있는가", f"{D01} §2.3"),
        _C("같은 소재·훅을 초반에 재탕하지 않는가(구독자 1만 미만 3~5초 후킹 재탕 금지)", f"{D01} §1"),
    ],
    "topic": [
        _C("포맷(스토리·쇼핑/랭킹/폭로·실험/속보·이슈)과 전개 구조가 서로 맞는가", f"{D01} §2.2"),
        _C("랭킹형이면 Build 구간 없이 3초부터 카운트다운(5위→1위)인가", f"{D01} §2.2"),
        _C("소재↔전개 구조↔보이스 음색↔말끝 억양이 한 세트(Persona Bundle)인가", f"{D05} §4.1"),
        _C("쇼핑 전환 방식(무대사 스티커/마지막 1.5초 CTA/조회수 견인 전용)이 정해졌고 억지 브릿지가 없는가", f"{D05} §4.2"),
        _C("조회수 견인 : 쇼핑 전환 = 6~7 : 3~4 혼합을 깨지 않는가(최근 job 근거가 있을 때만)", f"{D01} §1"),
    ],
    "script": [
        _C("0~2초 훅이 주제 명확성과 호기심 공백을 함께 채우고 상투적 인사가 없는가", f"{D01} §2.1"),
        _C("핵심 카피가 3단어 기본값을 따르거나, 변주했다면 이유가 있는가", f"{D01} §2.1"),
        _C("제목: 핵심 키워드 + 후킹 어휘 − TMI, 공백 제외 15~30자(홀수 우선)", f"{D01} §2.3"),
        _C("plan.json의 전개 구조 단계(beats)가 대본에 그대로 드러나는가", f"{D01} §2.2"),
        _C("사실·수치·가격 주장에 근거가 있는가(근거 없는 수치는 문제로 표시)", "사실 검증 원칙"),
        _C("반려 사유(rejections)가 다음 후보에 반영되었는가", f"{D01} §4 RSI"),
    ],
    "tts": [
        _C("단일 보이스 기본, Voice A·B 이중 합성이면 역할(메인/해설)이 나뉘어 있는가", f"{D01} §2.3"),
        _C("보이스 음색·말끝 억양이 소재·전개 구조와 한 세트인가", f"{D05} §4.1"),
        _C("TTS 입력(selected.tts.json)이 선택된 대본과 같은가", "studio 흐름"),
        _C("정렬(alignment.json)이 있어 자막 타이밍을 맞출 수 있는가", "studio 흐름"),
    ],
    "direction": [
        _C("연출 1순위 조합마다 선정 이유가 있고 사용자 수락/교체 이력과 어긋나지 않는가", f"{D01} §4 연출 선제안"),
        _C("자막 스타일 계층(발화자 색 분리·감정 강조·반전 박스·(괄호) 해설)이 소재에 맞는가", f"{D05} §2.4"),
        _C("효과음은 상황별 후보 풀에서 고르고 과하지 않은가", f"{D05} §4.4"),
        _C("BGM 분위기·시기가 소재와 맞는가", f"{D05} §3 bgm_mood_taxonomy"),
        _C("풀스크린 배경 위 자막은 투명 배경 + 선명한 드롭 섀도우인가", f"{D05} §4.4"),
        _C("예시 연출 요소를 고정 목록처럼 강요하지 않는가(하드코딩 금지)", f"{D01} §2.1"),
        _C("반려 사유가 재생성 후보에 반영되었는가", f"{D01} §4 RSI"),
    ],
    "render": [
        _C("9:16 최종 렌더 파일이 있고 미리보기와 구분되는가", "studio 흐름"),
        _C("16:9 원본 크롭이면 확대 배율 상한(1.4~1.7x)을 넘지 않는가", f"{D05} §4.3"),
        _C("100% 정지 이미지형이면 첫 2초 Ken Burns 100→108% 미세 줌인이 있는가", f"{D05} §4.2"),
        _C("믹스(BGM 덕킹·효과음 큐)가 대본 길이와 맞는가", "studio 흐름"),
    ],
    "approval": [
        _C("결정을 기다리는 패치가 남아 있지 않은가", "studio 3지선다"),
        _C("최종 승인 리비전이 현재 리비전과 같은가", "studio 3지선다"),
        _C("거부·수정 지시가 다음 패치에 반영되었는가", "studio 3지선다"),
        _C("Rollback 뒤 새 패치의 이유가 기록되어 있는가", "studio 3지선다"),
    ],
    "ab": [
        _C("최종 승인 직후 B버전 제안이 있었는가", f"{D01} §4 상시 A/B"),
        _C("B버전이 한 가지 변수(랭킹 순서·전개 구조·훅)만 바꾸는가", f"{D01} §4"),
        _C("B버전 타임라인도 최종 승인되었는가", "studio 흐름"),
    ],
    "upload": [
        _C("업로드 기록(완료 표시)이 있는가", "studio 흐름"),
        _C("업로드 제목이 제목 공식(15~30자, TMI 제거)을 지키는가", f"{D01} §2.3"),
    ],
    "capture": [
        _C("Studio 캡처에 지속률·조회수 화면이 들어 있는가", f"{D01} §4 캡처본 RSI"),
        _C("캡처 기간·시점을 알 수 있는가", f"{D01} §4"),
    ],
    "rsi": [
        _C("지속률 기준(20%→50%→60%+→70~80%)으로 단계를 진단했는가", f"{D01} §4"),
        _C("수락/교체/반려 이력이 다음 연출 제안(style_preferences)으로 이어지는가", f"{D01} §4 연출 RSI"),
        _C("3회 이상 반복된 작업을 스킬화 후보로 올렸는가", f"{D01} §4"),
        _C("반복 실패 요소(스타일 바꾸기 누적)를 개발 이슈로 올렸는가", f"{D01} §4"),
    ],
}


def default_checklist() -> Dict[str, Any]:
    stages = {s: [{"id": f"{s}-{i + 1}", **it} for i, it in enumerate(items)] for s, items in DEFAULT_ITEMS.items()}
    return {"version": 1, "updated_at": None, "stages": stages,
            "changelog": [{"version": 1, "at": None, "by": "default", "proposal_id": None,
                           "change": "기본값: docs/01·05 핵심 규칙에서 단계당 8개 이하로 뽑음"}]}


def supervisor_dir(index: Optional[Path] = None) -> Path:
    return media_root(index) / "supervisor"


def checklist_path(index: Optional[Path] = None) -> Path:
    return supervisor_dir(index) / "checklist.json"


def load_checklist(index: Optional[Path] = None) -> Dict[str, Any]:
    """저장된 체크리스트, 없으면 기본값(파일을 만들지 않는다)."""
    data = read_json(checklist_path(index))
    if not isinstance(data, dict) or not isinstance(data.get("stages"), dict):
        return default_checklist()
    return data


def stage_items(stage: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    notes.check_stage(stage)
    return list(load_checklist(index)["stages"].get(stage, []))


def _next_id(stage: str, items: List[Dict[str, Any]]) -> str:
    nums = [int(m.group(1)) for it in items for m in [re.fullmatch(rf"{re.escape(stage)}-(\d+)", it["id"])] if m]
    return f"{stage}-{max(nums, default=0) + 1}"


def apply_change(change: Dict[str, Any], by: str, proposal_id: Optional[str],
                 index: Optional[Path] = None) -> Dict[str, Any]:
    """change = {stage, action(add|edit|remove), item_id, text}. 체크리스트 version +1, changelog 한 줄.
    잘못된 변경은 JobError(항목 없음 → 409 '불가', 그 밖 → 422). 호출자는 notes._LOCK 안에서 부른다."""
    stage, action, item_id = change.get("stage"), change.get("action"), change.get("item_id")
    notes.check_stage(stage)
    data = copy.deepcopy(load_checklist(index))
    items = data["stages"].setdefault(stage, [])
    text = (change.get("text") or "").strip()
    if action in ("add", "edit") and not (0 < len(text) <= MAX_ITEM_TEXT):
        raise JobError(f"체크리스트 항목 글은 1~{MAX_ITEM_TEXT}자")
    if action == "add":
        if len(items) >= MAX_ITEMS:
            raise JobError(f"{stage} 체크리스트가 이미 {MAX_ITEMS}개라 추가 불가(먼저 빼거나 고치는 제안을 승인)")
        new_id = _next_id(stage, items)
        items.append({"id": new_id, "text": text, "source": f"감독 RSI {proposal_id or ''}".strip()})
        summary = f"{stage} 추가 {new_id}: {text}"
    elif action in ("edit", "remove"):
        cur = next((it for it in items if it["id"] == item_id), None)
        if cur is None:
            raise JobError(f"체크리스트 항목이 없어 적용 불가: {item_id!r}")
        if action == "edit":
            summary = f"{stage} 수정 {item_id}: {cur['text']} → {text}"
            cur["text"], cur["source"] = text, f"{cur.get('source', '')} · 감독 RSI {proposal_id or ''}".strip(" ·")
        else:
            items.remove(cur)
            summary = f"{stage} 삭제 {item_id}: {cur['text']}"
    else:
        raise JobError("action은 add, edit, remove 중 하나")
    at = now()
    data["version"] = int(data.get("version", 1)) + 1
    data["updated_at"] = at
    data["changelog"].append({"version": data["version"], "at": at, "by": by, "proposal_id": proposal_id,
                              "change": summary})
    write_json_atomic(checklist_path(index), data)
    return data
