"""흐름 대시보드 예시 데이터 (#126). `python studio/server.py --demo`와 test_flow_api.py가 쓴다.

seed(<임시 media 폴더>)는 그 폴더에만 쓴다(실제 저장소 media/는 절대 쓰지 않는다). 상태 변경은 진짜 API
(jobs·timeline·wizard·captures)로 하고, 결과물 파일(대본·음성·렌더 등)은 자리표시 내용으로 쓴다.
시각이 그럴듯하게 퍼지도록 seed 동안만 각 모듈의 now()를 가짜 시계로 바꾸고, 파일 수정 시각도 맞춘다.

예시 job (today 기준):
- pro-secret-item-<D-2>: 끝까지 — 승인, B버전(ranking_order) 승인, 업로드 완료, Studio 캡처 2장
- discovery-shop-<D-1>: 렌더 + 3지선다(승인·거부·수정·Rollback 뒤 새 패치) + 최종 승인, 업로드 전
- soldout-item-<D>:     연출 위자드 중간 — 자막 2개 선택, 효과음 후보 준비, BGM 재생성(반려 사유), 나머지 대기
노드별 첨부·피드백(#128): 작은 png·txt·wav, URL, 서랍 자료 2개(png·URL)와 그 연결, 피드백(열림·반영함·보류).
감독 판정·동의/반대·놓친 문제·개선안(#129): demo_supervisor.py (가짜 호출자, Claude 안 부름).
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import os
import struct
import sys
import wave
import zlib
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captures  # noqa: E402
import demo_supervisor  # noqa: E402
import feedback  # noqa: E402
import jobs  # noqa: E402
import notes  # noqa: E402
import supervisor_checklist  # noqa: E402
import supervisor_rsi  # noqa: E402
import timeline as T  # noqa: E402
import wizard  # noqa: E402
from job_store import DEFAULT_INDEX, SCHEMAS, write_json_atomic  # noqa: E402

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 24
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class Clock:
    def __init__(self, start: datetime):
        self.t = start.astimezone()

    def tick(self, minutes: float = 3) -> None:
        self.t += timedelta(minutes=minutes)

    def iso(self) -> str:
        return self.t.isoformat(timespec="seconds")


@contextlib.contextmanager
def _fake_time(clock: Clock) -> Iterator[None]:
    """jobs·timeline·wizard의 now()와 timeline.final_approve의 datetime.now()를 가짜 시계로."""
    real_dt = T.datetime

    class _DT(real_dt):  # type: ignore[misc, valid-type]
        @classmethod
        def now(cls, tz=None):
            return clock.t.astimezone(tz) if tz else clock.t

    saved = [(m, m.now) for m in (jobs, T, wizard, notes, feedback, supervisor_rsi, supervisor_checklist)]
    for m, _ in saved:
        m.now = clock.iso
    T.datetime = _DT
    try:
        yield
    finally:
        for m, fn in saved:
            m.now = fn
        T.datetime = real_dt


class Seeder:
    def __init__(self, index: Path, job_id: str, clock: Clock):
        self.index, self.job_id, self.clock = index, job_id, clock

    def touch(self, path: Path) -> None:
        ts = self.clock.t.timestamp()
        os.utime(path, (ts, ts))

    def write(self, path: Path, data: Any) -> Path:
        if isinstance(data, bytes):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        else:
            write_json_atomic(path, data)
        self.touch(path)
        return path

    def candidates(self, element: str, cands: List[Tuple[str, str]], files) -> None:
        folder = jobs.candidates_dir(self.job_id, element, self.index)
        for cid, label in cands:
            for suffix, data in files(cid, label):
                self.write(folder / f"{cid}{suffix}", data)

    def element(self, element: str, cands: List[Tuple[str, str]], choose: Optional[str] = None,
                agent: Optional[str] = None, rejects: Tuple[str, ...] = (), files=None, minutes: float = 4) -> None:
        """(반려 사유마다: 후보 → 전부 반려) → 후보 준비 → (choose가 있으면) 선택."""
        files = files or (lambda cid, label: [(".json", {"id": cid, "label": label, "element": element})])
        labels = dict(cands)
        pick = {"id": agent, "label": labels[agent]} if agent else None
        for reason in rejects:
            self.candidates(element, cands, files)
            jobs.candidates_ready(self.job_id, element, pick, "채널 선호 1순위", index=self.index)
            self.clock.tick(minutes)
            jobs.reject_all(self.job_id, element, reason, index=self.index)
            self.clock.tick(minutes)
        self.candidates(element, cands, files)
        jobs.candidates_ready(self.job_id, element, pick, "레퍼런스 상위 패턴" if pick else None, index=self.index)
        self.clock.tick(minutes)
        if choose:
            jobs.select(self.job_id, element, {"id": choose, "label": labels[choose]}, index=self.index)
            self.clock.tick(minutes / 2)

    def plan(self, fmt: str, structure: str, material: Dict[str, Any]) -> None:
        self.write(media(self.index) / self.job_id / "plan.json", {
            "version": 1, "job_id": self.job_id, "channel": self.job_id[:-11], "format": fmt,
            "created_at": self.clock.iso(), "material": material,
            "structure": {"id": fmt, "name": structure, "reason": "레퍼런스 상위 10편 중 7편이 같은 전개"},
            "beats": [{"order": 1, "id": "hook", "name": "훅", "start_s": 0, "end_s": 2},
                      {"order": 2, "id": "body", "name": "전개", "start_s": 2, "end_s": 20},
                      {"order": 3, "id": "payoff", "name": "결론", "start_s": 20, "end_s": 27}],
            "persona_bundle": {"topic": material["title"], "voice_mode": "dual"}})
        self.clock.tick(6)

    def script_and_voice(self, hook_rejects: Tuple[str, ...] = ()) -> None:
        self.element("훅", [("h1", "이 가격, 실화입니까?"), ("h2", "아무도 몰랐던 진짜 이유"), ("h3", "사장님이 숨긴 비밀")],
                     choose="h2", agent="h1", rejects=hook_rejects)
        script = lambda cid, label: [(".json", {"id": cid, "label": label, "lines": [{"text": label, "voice": "A"}]}),  # noqa: E731
                                     (".tts.json", [{"text": label, "voice": "A"}])]
        self.element("대본", [("s1", "단정형 3단 구성"), ("s2", "질문형 랭킹 구성")], choose="s1", agent="s1",
                     files=script, minutes=8)
        voice = lambda cid, label: [(".wav", WAV), (".json", {"take": cid, "lines": []})]  # noqa: E731
        self.element("음성", [("take1", "메인 보이스 1.05배"), ("take2", "메인 보이스 1.0배")], choose="take1",
                     files=voice, minutes=5)
        self.write(jobs.element_dir(self.job_id, "음성", self.index) / "alignment.json",
                   {"source": "manifest", "lines": [], "duration_sec": 26.5})

    def direction(self, upto: Optional[int] = None) -> None:
        steps = [("자막 스타일", [("c1", "흰 글자 + 검정 섀도우"), ("c2", "노랑 강조 보색")], "c2", "c1"),
                 ("자막 효과", [("c1", "팝인"), ("c2", "타자기")], "c1", "c1"),
                 ("효과음", [("c1", "뽁 팝"), ("c2", "휙 스와이프")], "c1", "c1"),
                 ("BGM", [("c1", "라이트 코믹 112bpm"), ("c2", "긴장감 신스")], "c1", "c1"),
                 ("배경 스타일", [("c1", "블러 확대"), ("c2", "단색 그라데이션")], "c1", "c1"),
                 ("화면 효과", [("c1", "스케일 바운스"), ("c2", "흔들림")], "c1", "c1")]
        for name, cands, choose, agent in steps[:upto]:
            self.element(name, cands, choose=choose, agent=agent)

    def render(self) -> None:
        self.element("영상 소스", [("v1", "제품 클로즈업 3컷")], choose="v1", files=lambda cid, label: [(".mp4", MP4)])
        mix = media(self.index) / self.job_id / "믹스"
        self.write(mix / "mix.wav", WAV)
        self.write(mix / "mix.json", {"bgm": "라이트 코믹 112bpm", "ducking": [[0, 26.5]], "cues": []})
        self.clock.tick(12)
        out = media(self.index) / self.job_id / "렌더"
        self.write(out / "preset-1.mp4", MP4)
        self.write(out / "preset-1.json", {"preset_id": "preset-1", "width": 1080, "height": 1920, "fps": 30})
        self.write(out / "preset-1_thumb.png", PNG)
        self.clock.tick(5)

    def timeline(self, steps: List[Tuple[str, Any]], variant: Optional[str] = None) -> None:
        """steps: ("patch", 지시) ("approve"|"reject",) ("revise", 재지시) ("rollback", 리비전) ("final",)."""
        tl = initial_timeline(self.job_id, variant)
        T.init_timeline(self.job_id, tl, self.index, variant)
        self.touch(T.timeline_dir(self.job_id, self.index, variant) / "snapshots" / "0.json")
        self.clock.tick(10)
        n, last = 3, None
        for step in steps:
            kind = step[0]
            if kind == "patch":
                n += 1
                cur = T.get_timeline(self.job_id, self.index, variant)
                patched = copy.deepcopy(T.content(cur))
                patched["edits"].append({"id": f"ed_{n:02d}", "op": "pause_insert", "start": 2.0 + n,
                                         "params": {"duration_sec": 0.3}})
                last = T.propose_patch(self.job_id, step[1], patched, ["pause_insert"], self.index, variant)["id"]
            elif kind == "approve":
                T.approve(self.job_id, last, self.index, variant)
            elif kind == "reject":
                T.reject(self.job_id, last, self.index, variant)
            elif kind == "revise":
                T.revise(self.job_id, last, step[1], self.index, variant)
            elif kind == "rollback":
                T.rollback(self.job_id, step[1], self.index, variant)
            elif kind == "final":
                T.final_approve(self.job_id, self.index, variant)
            self.clock.tick(4)


def media(index: Path) -> Path:
    return index.parent


def initial_timeline(job_id: str, variant: Optional[str] = None) -> Dict[str, Any]:
    tl = json.loads((SCHEMAS / "samples" / "timeline.sample.json").read_text(encoding="utf-8"))
    tl.update(job_id=job_id, revision=0, patches=[], variant="B" if variant else "A")
    tl["edits"] = [{k: v for k, v in e.items() if k != "patch"} for e in tl["edits"] if "patch" not in e]
    return tl


INBOX = [
    {"id": "dl-001", "source": "naver_datalab", "title": "편의점 반값 도시락 품절 대란", "keywords": ["편의점", "도시락"]},
    {"id": "adv-002", "source": "creator_advisor", "title": "다이소 숨은 꿀템 TOP 5", "keywords": ["다이소", "꿀템"]},
    {"id": "dl-003", "source": "naver_datalab", "title": "코스트코 회원만 아는 비밀 상품", "keywords": ["코스트코"]},
    {"id": "man-004", "source": "manual", "title": "품절템 재입고 알림 꿀팁", "keywords": ["품절", "재입고"]},
]


def seed(media_dir: Path, today: Optional[date] = None) -> Path:
    """media_dir(임시 폴더)에 예시 inbox·job 3개를 만들고 index.json 경로를 돌려준다."""
    media_dir = Path(media_dir).resolve()
    if media_dir == DEFAULT_INDEX.parent.resolve():
        raise ValueError("demo.seed는 실제 media/에 쓰지 않는다")
    index = media_dir / "index.json"
    today = today or date.today()
    days = [today - timedelta(days=2), today - timedelta(days=1), today]
    start = [datetime.combine(d, time(9, 30)) for d in days]
    start[2] = min(start[2], datetime.now() - timedelta(hours=2))
    clock = Clock(start[0] - timedelta(hours=6))
    items = []
    for i, it in enumerate(INBOX):
        items.append({**it, "url": f"https://example.com/{it['id']}", "collected_at": clock.iso()})
        clock.tick(30 + i)
    write_json_atomic(media_dir / "inbox.json", {"version": 1, "updated": clock.iso(), "items": items})
    mat = lambda it: {"kind": "inbox", "id": it["id"], "title": it["title"], "url": it["url"],  # noqa: E731
                      "source": it["source"], "keywords": it["keywords"]}

    with _fake_time(clock):
        # 1) 끝까지 간 job: 승인 + B버전 + 업로드 + 캡처
        clock.t = start[0].astimezone()
        j1 = jobs.job_id_for("pro-secret-item", days[0])
        jobs.create_job("pro-secret-item", days[0], index=index)
        s = Seeder(index, j1, clock)
        s.plan("ranking", "카운트다운 랭킹", mat(items[1]))
        s.script_and_voice()
        s.direction()
        s.render()
        s.timeline([("patch", "2초 지점에 0.3초 쉼"), ("approve",), ("final",)])
        v = "ranking_order"
        ab = media_dir / j1 / "ab" / v
        s.write(ab / "script.json", {"lines": [{"text": "1위부터 공개합니다", "voice": "A"}]})
        s.write(ab / "script.tts.json", [{"text": "1위부터 공개합니다", "voice": "A"}])
        s.write(ab / "ab_test.json", {"source_job": j1, "variant": "B", "status": "진행", "created_at": clock.iso(),
                                      "variation": {"type": v, "description": "TOP 5를 1위→5위로 뒤집어 보상 선제시"},
                                      "timeline": f"media/{j1}/ab/{v}/timeline/timeline.json"})
        s.timeline([("patch", "1위 공개 직후 0.3초 쉼"), ("approve",), ("final",)], variant=v)
        clock.tick(40)
        jobs.complete(j1, index=index)
        clock.tick(60 * 20)
        for name in ("retention.png", "views.png"):
            saved = captures.save_captures(j1, [{"filename": name, "data": PNG + name.encode()}], index)
            s.touch(media_dir / saved[0]["path"])
            clock.tick(2)

        # 2) 렌더 + 3지선다(승인·거부·수정·Rollback) + 최종 승인
        clock.t = start[1].astimezone()
        j2 = jobs.job_id_for("discovery-shop", days[1])
        jobs.create_job("discovery-shop", days[1], index=index)
        s = Seeder(index, j2, clock)
        s.plan("story", "반전 스토리", mat(items[0]))
        s.script_and_voice(hook_rejects=("첫 문장이 너무 길다",))
        s.direction()
        s.render()
        s.timeline([("patch", "2초 지점에 0.3초 쉼"), ("approve",),
                    ("patch", "훅 자막 더 크게"), ("reject",),
                    ("patch", "결론 앞에 쉼 넣기"), ("revise", "쉼을 0.5초로 줄여서"),
                    ("patch", "결론 앞에 0.5초 쉼"), ("approve",),
                    ("rollback", 1),
                    ("patch", "BGM 볼륨 한 단계 낮춤"), ("approve",), ("final",)])

        # 3) 연출 위자드 중간
        clock.t = start[2].astimezone()
        j3 = jobs.job_id_for("soldout-item", days[2])
        jobs.create_job("soldout-item", days[2], index=index)
        s = Seeder(index, j3, clock)
        s.plan("expose", "폭로형", {**mat(items[3]), "kind": "text", "id": None})
        s.script_and_voice()
        s.direction(upto=2)
        s.element("효과음", [("c1", "뽁 팝"), ("c2", "휙 스와이프")], agent="c1")
        s.element("BGM", [("c1", "잔잔한 피아노"), ("c2", "로파이")], agent="c1")
        jobs.reject_all(j3, "BGM", "너무 잔잔함, 더 경쾌하게", index=index)
        wizard.set_step(j3, "효과음", index)
        seed_notes(index, j1, j2, j3, clock)
        demo_supervisor.seed(index, j1, j2, j3, clock)
    return index


def tiny_png(rgb: Tuple[int, int, int], w: int = 96, h: int = 54) -> bytes:
    """단색 + 가로줄 PNG(미리보기용)."""
    rows = b"".join(bytes(1) + bytes((rgb if (y // 9) % 2 else (240, 240, 240)) * w) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    return PNG[:8] + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def tiny_wav(freq: float = 660, sec: float = 0.4, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
                               for i in range(int(sec * rate))))
    return buf.getvalue()


def seed_notes(index: Path, j1: str, j2: str, j3: str, clock: Clock) -> None:
    f = lambda data, name: (io.BytesIO(data), name)  # noqa: E731
    lib = notes.library_add_files([f(tiny_png((255, 109, 90)), "thumb-reference.png")], ["썸네일", "레퍼런스"],
                                  "빨간 강조 썸네일 — 조회수 상위 3편 공통", source="demo", index=index)[0]
    notes.library_add_url("https://www.youtube.com/shorts/example", "경쟁 채널 랭킹형 예시", ["랭킹", "훅"],
                          "1위 선공개 패턴", index=index)
    clock.tick(5)
    notes.add_files(j3, "direction", [f(tiny_png((79, 140, 255)), "subtitle-ref.png"),
                                      f(tiny_wav(), "pop-sfx.wav")], ["자막"], "자막은 이 느낌(파랑 박스)", "demo", index)
    hook_txt = "\n".join(["훅 후보 메모", "- 품절 전에 꼭 보세요", "- 재입고 알림 3초 컷", ""]).encode("utf-8")
    notes.add_files(j3, "script", [f(hook_txt, "hook-notes.txt")], ["훅"], "", "demo", index)
    notes.add_url(j3, "inbox", "https://example.com/restock-news", "재입고 기사", ["출처"], index=index)
    notes.link_library(j3, "direction", lib["id"], "썸네일 색감 참고", index=index)
    notes.link_library(j2, "render", lib["id"], index=index)
    clock.tick(3)
    fb = feedback.add_feedback(j3, "direction", "BGM이 너무 잔잔함 — 효과음과 박자 맞춰서", index=index)
    feedback.add_feedback(j3, "direction", "자막 노랑 강조는 2초 이상 유지", index=index)
    clock.tick(4)
    feedback.update_feedback(j3, fb["id"], applied_to="BGM 재생성 사유로 반영", index=index)
    old = feedback.add_feedback(j2, "approval", "결론 앞 쉼이 길다", index=index)
    clock.tick(6)
    feedback.update_feedback(j2, old["id"], status=feedback.APPLIED, applied_to="패치: 쉼을 0.5초로 줄여서", index=index)
    hold = feedback.add_feedback(j1, "rsi", "A/B 결과 나오면 훅 길이와 비교", index=index)
    feedback.update_feedback(j1, hold["id"], status=feedback.HOLD, index=index)
