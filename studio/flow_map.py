"""전 과정 지도 정의 (#143). 사용자 승인 시안 media/dashboard_map/draft.html(2026-12-17)을 그대로 옮긴 고정 데이터.

영역(점선 상자) → (B만) 세부 영역 → 노드. 상태 계산은 flow_map_status.py, 화면은 static/dashboard/map.js.
노드 필드:
- id·label·desc: 카드 제목·설명.  avail: have(있음)·part(일부·다른 곳에 묻힘)·none(없음, 준비 중).
- tags: [(종류, 글)] 종류 tk=티키타카 핵심 · rsi=RSI 대상 · user=사용자 결정.  pool: POOL 칩(마지막 '+ …'은 회색 추가 칩).
- legacy: 예전 11칸 흐름 노드 id(flow.NODES). 첫 번째가 첨부·피드백·감독 단계(stage)다. 없으면 [] (메모 불가).
- link: 열 화면. {job}은 job id로 바뀐다. 'panel:supervisor'·'panel:drawer'는 대시보드 안 패널. job이 필요한 링크는 전체 보기에서 숨긴다.
- gate: 사용자 결정 게이트(빨간 테두리).  rule: 카드에 그대로 보이는 규칙 글.
연결선: FLOW(실선, 작업 순서), LEARN(보라 점선, 배운 것이 돌아가는 길, 글 선택).
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

HAVE, PART, NONE = "have", "part", "none"
AVAIL = {HAVE: "있음", PART: "일부", NONE: "준비 중"}
TAG_KINDS = {"tk": "티키타카 핵심", "rsi": "RSI 대상", "user": "사용자 결정"}
SCORE_RULE = "쇼핑 스티커 있음 → 조회수×클릭률 · 없음 → 조회수"
WIZ = "/studio/{job}?step="


def N(nid: str, label: str, desc: str, avail: str, tags: Tuple[Tuple[str, str], ...] = (), pool: Tuple[str, ...] = (),
      legacy: Tuple[str, ...] = (), link: str = "", link_label: str = "", wide: bool = False, gate: bool = False,
      rule: str = "") -> Dict[str, Any]:
    return {"id": nid, "label": label, "desc": desc, "avail": avail,
            "tags": [{"kind": k, "text": t} for k, t in tags], "pool": list(pool), "legacy": list(legacy),
            "stage": legacy[0] if legacy else None, "link": link, "link_label": link_label, "wide": wide,
            "gate": gate, "rule": rule}


TK, RSI, USER = ("tk", "티키타카"), ("rsi", "RSI"), ("user", "사용자")

ZONES: List[Dict[str, Any]] = [
    {"id": "A", "title": "A. 준비 · 자산", "note": "영상마다 하진 않음 · 계속 쌓임", "row": 1, "subs": [], "nodes": [
        N("goal", "채널 정의·성공 점수", "성공 점수 기준", PART, (("user", "기준은 사용자"),), rule=SCORE_RULE),
        N("voice", "보이스 노드", "목소리 ↔ 잘 터진 주제·연출 연결", HAVE, (RSI,), link="/voices", link_label="보이스 라이브러리"),
        N("media", "소재 자산", "누끼 이미지 · 짤 · 짧은 영상 · BGM · 효과음 · 글꼴", PART,
          link="panel:drawer", link_label="참고 자료 서랍"),
        N("vault", "지식 vault (옵시디언형)", "규칙·이론·가설·인물·패턴 노드와 연결선", PART, (TK, RSI)),
    ]},
    {"id": "B", "title": "B. 만들기", "note": "", "row": 2, "nodes": [], "subs": [
        {"id": "B1", "title": "B1 수집", "nodes": [
            N("tpool", "소재 POOL", "점점 넓혀 감", HAVE,
              pool=("YouTube 롱폼", "레퍼런스·아웃라이어", "쿠팡", "사용자 링크·소재", "틱톡", "릴스", "+ 발견되면 추가"),
              legacy=("inbox",), link="/inbox", link_label="인박스 데이터(JSON)", wide=True),
            N("pick", "소재 선별", "중복이어도 구조·연출·소스가 다르면 OK · 시기(R-07)", PART,
              legacy=("inbox",), link=WIZ + "소재", link_label="위자드 · 소재"),
            N("nopool", "안 되는 소재 POOL", "RSI·레퍼런스 수집 중 '어떻게든 안 됨' 기록", NONE, (RSI,)),
            N("mpool", "재료 POOL · 확보", "원본 영상·이미지 받기, 점점 넓혀 감", NONE,
              pool=("틱톡", "샤오홍슈", "릴스", "핀터레스트", "보관 짤·짧은 영상", "YouTube", "+ 추가"), wide=True),
        ]},
        {"id": "B2", "title": "B2 기획", "nodes": [
            N("type", "제작 유형 분기", "① 롱폼 → 숏폼 잘라내기  ② 여러 숏폼·이미지 소스 조합", NONE, wide=True),
            N("plan", "구조·약속 설계", "순위형·통념깨기 등 · 무엇을 약속하고 언제 보여줄지", PART, (TK,),
              legacy=("topic",), link=WIZ + "기획", link_label="위자드 · 기획"),
            N("script", "대본·훅 (Gemini 스킬)", "사실 초안 → Gemini 다듬기 → 사실 재확인", PART, (RSI,),
              legacy=("script",), link=WIZ + "훅", link_label="위자드 · 훅"),
            N("tts", "음성", "읽기 변환·합성·속도·쉼 · 보이스 노드에서 선택", HAVE,
              legacy=("tts",), link=WIZ + "음성", link_label="위자드 · 음성"),
        ]},
        {"id": "B3", "title": "B3 렌더", "nodes": [
            N("cut", "영상 고르기·자르기", "어느 구간을 쓸지 · 9:16 · 컷=자막 경계", PART,
              (("tk", "티키타카 핵심"), ("rsi", "RSI 핵심")), link=WIZ + "영상 소스", link_label="위자드 · 영상 소스"),
            N("dir", "연출", "고정 제목·자막 강조·효과음·BGM·스티커·루프", HAVE, (("tk", "티키타카 핵심"),),
              legacy=("direction",), link=WIZ + "자막 스타일", link_label="위자드 · 연출"),
            N("render", "렌더", "합성·믹싱·음량", HAVE, (("tk", "티키타카 핵심"),),
              legacy=("render",), link=WIZ + "렌더", link_label="위자드 · 렌더"),
            N("sup", "자동 검사 (감독)", "규칙·vault 사용 · 금지사항 생기면 추가", PART, (RSI,),
              link="panel:supervisor", link_label="감독 패널"),
            N("review", "사람 검토", "승인/수정/거부 · 사람 개입률을 점점 줄임", HAVE, (USER, RSI),
              legacy=("approval",), link="/studio/{job}/review", link_label="9:16 검토 화면"),
            N("ab", "A/B 버전", "초반엔 A·B 둘 다 간격 두고 업로드", PART,
              legacy=("ab",), link="/studio/{job}/review", link_label="검토 화면 · A/B"),
        ]},
    ]},
    {"id": "C", "title": "C. 내보내기", "note": "", "row": 3, "subs": [], "nodes": [
        N("pkg", "업로드 패키지", "제목·설명·해시태그·커버·키워드(SEO)·쇼핑 태그·공개 시각", NONE, (RSI,)),
        N("up", "업로드 실행", "youtube-publisher", HAVE, legacy=("upload",)),
        N("upchk", "업로드 확인", "처리 완료·쇼핑 연결 · 제한·저작권 경고는 사용자가 결정", NONE,
          (("user", "사용자 결정권"),), gate=True),
    ]},
    {"id": "D", "title": "D. 재기", "note": "", "row": 3, "subs": [], "nodes": [
        N("metric", "시점별 지표", "1h·24h·72h·7d · 넘김률·지속 곡선·좋아요·댓글·쇼핑 클릭·구독", PART, legacy=("capture",)),
        N("score", "성공 점수 계산", "채널 정의 기준 적용", NONE, rule=SCORE_RULE),
        N("cmt", "댓글 수집", "다음 소재·시청자 반응 기록에 사용", NONE),
    ]},
    {"id": "E", "title": "E. 배우기", "note": "", "row": 4, "subs": [], "nodes": [
        N("diag", "비교 진단", "채널 평균·A/B·레퍼런스 · 어디서 이탈했나", NONE, legacy=("rsi",)),
        N("hyp", "가설", "H-xx", PART, (TK,), legacy=("rsi",)),
        N("theory", "이론", "근거 3회 이상 → 이론(규칙)", PART),
        N("counter", "반례·예외", "깨지는 순간 기록 · 적용 범위를 나눔", PART),
    ]},
    {"id": "F", "title": "F. 고치기", "note": "", "row": 4, "subs": [], "nodes": [
        N("prop", "반영 제안", "스킬·규칙·감독 체크리스트·프리셋·프롬프트", PART),
        N("appr", "승인", "사용자 · 잠금은 비밀값만", PART, (USER,)),
        N("apply", "적용", "버전·변경 기록", PART),
        N("effect", "효과 추적", "적용 후 영상이 나아졌나 · 아니면 되돌림", NONE),
    ]},
    {"id": "Z", "title": "모든 단계 공통", "note": "", "row": 5, "bar": True, "subs": [], "nodes": [
        N("c_fb", "피드백 루프", "수용·비판 → 반영 · 피드백 센터", HAVE,
          link="/feedback/center?job={job}", link_label="피드백 센터"),
        N("c_sup", "감독 에이전트", "단계마다 판정", HAVE, link="panel:supervisor", link_label="감독 패널"),
        N("c_cost", "시간·비용 기록", "단계별", NONE),
        N("c_vault", "지식 vault 연결", "모든 노드가 참고·기록", PART),
    ]},
]

FLOW: List[Tuple[str, str]] = [
    ("tpool", "pick"), ("pick", "nopool"), ("pick", "mpool"), ("mpool", "type"), ("type", "plan"), ("plan", "script"),
    ("script", "tts"), ("tts", "cut"), ("cut", "dir"), ("dir", "render"), ("render", "sup"), ("sup", "review"),
    ("review", "ab"), ("ab", "pkg"), ("pkg", "up"), ("up", "upchk"), ("upchk", "metric"), ("metric", "score"),
    ("score", "cmt"), ("cmt", "diag"), ("diag", "hyp"), ("hyp", "theory"), ("hyp", "counter"), ("theory", "prop"),
    ("counter", "prop"), ("prop", "appr"), ("appr", "apply"), ("apply", "effect"), ("voice", "tts"),
    ("media", "mpool"), ("goal", "score")]
LEARN: List[Tuple[str, str, str]] = [
    ("effect", "diag", "재측정"), ("apply", "cut", ""), ("apply", "dir", ""), ("apply", "script", ""),
    ("apply", "sup", ""), ("apply", "pkg", ""), ("apply", "voice", ""), ("cmt", "pick", "다음 소재"),
    ("cmt", "nopool", ""), ("theory", "vault", "이론 저장"), ("counter", "vault", ""),
    ("review", "sup", "사람이 빠지도록")]


def all_nodes() -> List[Dict[str, Any]]:
    """화면 순서(영역 → 세부 → 노드)대로 노드에 zone·sub를 붙여 돌려준다."""
    out = []
    for z in ZONES:
        for n in z["nodes"]:
            out.append({**n, "zone": z["id"], "sub": None})
        for s in z["subs"]:
            out += [{**n, "zone": z["id"], "sub": s["id"]} for n in s["nodes"]]
    return out


def edges() -> List[Dict[str, Any]]:
    return [{"from": a, "to": b, "kind": "flow"} for a, b in FLOW] + \
        [{"from": a, "to": b, "kind": "learn", "label": t} for a, b, t in LEARN]


def zones_outline() -> List[Dict[str, Any]]:
    """노드 없이 영역·세부 영역의 배치 정보만(노드 id 목록)."""
    return [{"id": z["id"], "title": z["title"], "note": z["note"], "row": z["row"], "bar": z.get("bar", False),
             "nodes": [n["id"] for n in z["nodes"]],
             "subs": [{"id": s["id"], "title": s["title"], "nodes": [n["id"] for n in s["nodes"]]} for s in z["subs"]]}
            for z in ZONES]
