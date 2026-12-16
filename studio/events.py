"""studio 서버 안의 변경 알림 방송기와 SSE 스트림 (T-18, #93).

- 엔드포인트가 job·요소·타임라인·위자드·캡처를 바꾸면 Broadcaster.publish()로 이벤트를 낸다.
- GET /events 구독자는 자기 asyncio.Queue로 받는다. publish는 스레드풀(동기 엔드포인트)에서도 부를 수 있다.
- 프로세스 안에서만 돈다(서버 1개 가정). 지난 이벤트는 다시 보내지 않는다: 다시 연결하면 GET으로 상태를 읽는다.
- 느린 구독자는 큐가 차면 가장 오래된 이벤트를 버린다(서버를 막지 않는다).

이벤트 모양: {"id": <1부터 증가>, "type": "job"|"element"|"timeline"|"wizard"|"capture"|"selection"|"inbox"|"note"|"supervisor"|"feedback"|"voice",
              "job_id": ..., "action": ..., (타입별 추가 필드), "at": <로컬 ISO 시각>}
SSE 한 건: "id: <id>\\nevent: <type>\\ndata: <JSON>\\n\\n", 하트비트: ": ping\\n\\n"
"""
from __future__ import annotations

import asyncio
import itertools
import json
import sys
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from job_store import now  # noqa: E402

QUEUE_SIZE = 256


class Broadcaster:
    def __init__(self, queue_size: int = QUEUE_SIZE) -> None:
        self._subs: List[Tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self.queue_size = queue_size

    @property
    def subscribers(self) -> int:
        with self._lock:
            return len(self._subs)

    def subscribe(self) -> asyncio.Queue:
        """이벤트 루프 안에서 부른다."""
        q: asyncio.Queue = asyncio.Queue(self.queue_size)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]

    def publish(self, type_: str, job_id: Optional[str] = None, **fields: Any) -> Dict[str, Any]:
        event = {"id": next(self._ids), "type": type_, "job_id": job_id, **fields, "at": now()}
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_put, q, event)
            except RuntimeError:  # 루프가 이미 닫힘: 끊긴 구독자
                self.unsubscribe(q)
        return event


def _put(q: asyncio.Queue, event: Dict[str, Any]) -> None:
    if q.full():
        q.get_nowait()  # 가장 오래된 이벤트를 버린다
    q.put_nowait(event)


def format_event(event: Dict[str, Any]) -> str:
    data = json.dumps(event, ensure_ascii=False)
    return f"id: {event['id']}\nevent: {event['type']}\ndata: {data}\n\n"


HEARTBEAT = ": ping\n\n"


async def stream(bus: Broadcaster, heartbeat: float, job_id: Optional[str] = None,
                 is_disconnected: Optional[Callable[[], Any]] = None) -> AsyncIterator[str]:
    """구독 → (이벤트 | heartbeat초마다 ping) 무한 반복. job_id를 주면 그 job 이벤트만."""
    q = bus.subscribe()
    try:
        yield ": connected\n\n"
        while True:
            try:
                event = await asyncio.wait_for(q.get(), timeout=heartbeat)
            except asyncio.TimeoutError:
                if is_disconnected is not None and await is_disconnected():
                    return
                yield HEARTBEAT
                continue
            if job_id is None or event.get("job_id") == job_id:
                yield format_event(event)
    finally:
        bus.unsubscribe(q)
