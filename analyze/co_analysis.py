"""레퍼런스 공동 분석 CLI (T-08, #35) — 개발 단계 전용, 배포 버전 제외 (docs/02 FR-04, docs/05).

순서(docs/01 §4): 에이전트 1차 분석 → 사용자 1차 의견 → 에이전트 검토/반박 → 사용자 최종 결정 → 지식 DB 패치 제안.

  SHORTS_DEV_MODE=1 python -m analyze.co_analysis analyze REF_ID          # Claude(neon) 1차 분석
  SHORTS_DEV_MODE=1 python -m analyze.co_analysis opinion REF_ID "의견"    # 또는 --file 의견.txt
  SHORTS_DEV_MODE=1 python -m analyze.co_analysis review  REF_ID          # Claude(neon) 검토/반박
  SHORTS_DEV_MODE=1 python -m analyze.co_analysis decide  REF_ID "결정"    # 저장 + Claude(carbon) 패치 제안
  SHORTS_DEV_MODE=1 python -m analyze.co_analysis status  REF_ID
  SHORTS_DEV_MODE=1 python -m analyze.co_analysis patch   REF_ID          # 제안을 diff로 (적용 안 함)

- 상태: media/<REF_ID>/analysis/analysis.json의 co_analysis (analyze.pipeline 또는 Gemini 초안이 먼저 있어야 함).
  단계마다 {text, at(KST)}. 상세 출력은 media/<REF_ID>/co_analysis/<단계>.json, 패치 제안은 knowledge_patch.json.
- 앞 단계 없이 뒤 단계 불가. 채워진 단계 재실행은 --redo로만(그 단계와 뒤 단계를 지운다).
- 쓰기 전 analysis.json 전체를 스키마로 검증하고 원자적으로 쓴다. prompts/에는 쓰지 않는다.
종료 코드: 0 = 완료, 1 = 상태/입력/검증/Claude 오류, 2 = 사용법 오류, 3 = 개발 모드 아님.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __name__ == "__main__" and not __package__:  # `python analyze/co_analysis.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "analyze"

from . import co_context as ctx  # noqa: E402
from .co_patch import render_diff, validate_entries  # noqa: E402
from .common import ROOT, atomic_write_json, rel  # noqa: E402
from .pipeline import validate  # noqa: E402

DEV_ENV = "SHORTS_DEV_MODE"
GATE_MSG = (f"공동 분석은 개발 단계 전용 기능입니다(배포 버전 제외). 실행하려면 환경변수 {DEV_ENV}=1 을 설정하세요.")
KST = timezone(timedelta(hours=9))
REF_ID = re.compile(r"^[A-Za-z0-9_-]+$")
STEPS = (("analyze", "agent_analysis"), ("opinion", "user_opinion"),
         ("review", "agent_review"), ("decide", "user_decision"))
ORDER = [c for c, _ in STEPS]
KEY = dict(STEPS)
STEP_FILES = {"analyze": ("analyze.json",), "opinion": (), "review": ("review.json",),
              "decide": ("knowledge_patch.json",)}
PATCH_FILE = "knowledge_patch.json"


class CoError(RuntimeError):
    """사용자에게 그대로 보여 줄 상태/입력 오류."""


def now_kst():
    return datetime.now(KST).isoformat(timespec="seconds")


def default_call(**kw):
    """Claude API 창구(scripts/llm.py). 키는 ANTHROPIC_API_KEY 또는 .env."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import llm  # noqa: E402

    return llm.call_json(effort="high", max_tokens=32000, **kw)


class Session:
    def __init__(self, ref_id, media_root=None, db_path=None, call=None, out=None):
        if not REF_ID.match(ref_id or ""):
            raise CoError(f"REF_ID 형식 오류(영문·숫자·-·_만): {ref_id!r}")
        self.ref_id = ref_id
        base = Path(media_root or ROOT / "media") / ref_id
        self.analysis_path = base / "analysis" / "analysis.json"
        self.co_dir = base / "co_analysis"
        self.db_path = db_path or ctx.DB_PATH
        self.call = call or default_call
        self.out = out or sys.stdout

    # --- 상태 읽기 ---
    def load(self):
        if not self.analysis_path.is_file():
            raise CoError(f"analysis.json 없음: {rel(self.analysis_path)} — 먼저 `python -m analyze.pipeline run ... "
                          f"--id {self.ref_id}`(또는 Gemini 초안 병합)으로 만드세요.")
        return json.loads(self.analysis_path.read_text(encoding="utf-8"))

    def step_json(self, name):
        p = self.co_dir / name
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    def say(self, *lines):
        for line in lines:
            print(line, file=self.out)

    # --- 순서·재실행 ---
    def check_order(self, analysis, cmd, redo):
        co = analysis.get("co_analysis") or {}
        idx = ORDER.index(cmd)
        for prev in ORDER[:idx]:
            if KEY[prev] not in co:
                raise CoError(f"순서 오류: '{prev}' 단계가 아직 없습니다. 먼저 `{prev} {self.ref_id}`를 실행하세요.")
        if KEY[cmd] in co and not redo:
            raise CoError(f"'{cmd}' 단계는 이미 완료됨({co[KEY[cmd]].get('at', '')}). 다시 하려면 --redo "
                          "(이 단계와 뒤 단계가 지워집니다).")
        cleared = [c for c in ORDER[idx:] if KEY[c] in co]
        files = [self.co_dir / f for c in ORDER[idx:] for f in STEP_FILES[c] if (self.co_dir / f).is_file()]
        if redo and (cleared or files):
            self.say("--redo: 다음을 지웁니다 → " + ", ".join(
                [f"co_analysis.{KEY[c]}" for c in cleared] + [rel(f) for f in files]))
        return idx, files

    def commit(self, analysis, cmd, text, outputs, stale_files):
        """단계 저장: 뒤 단계 정리 → 스키마 검증 → 단계 파일·analysis.json 원자적 쓰기."""
        idx = ORDER.index(cmd)
        co = {k: v for k, v in (analysis.get("co_analysis") or {}).items()
              if k not in {KEY[c] for c in ORDER[idx:]}}
        co[KEY[cmd]] = {"text": text, "at": now_kst()}
        analysis["co_analysis"] = {KEY[c]: co[KEY[c]] for c in ORDER if KEY[c] in co}
        errors = validate(analysis)
        if errors:
            raise CoError("스키마 검증 실패 — 아무것도 쓰지 않음:\n  " + "\n  ".join(errors))
        for f in stale_files:
            f.unlink()
        for name, data in outputs.items():
            atomic_write_json(self.co_dir / name, data)
        atomic_write_json(self.analysis_path, analysis)

    def ask(self, **kw):
        try:
            out = self.call(**kw)
        except Exception as e:  # noqa: BLE001 — 키 없음·네트워크·거절 등은 모두 아무것도 쓰지 않고 끝낸다
            raise CoError(f"Claude 호출 실패({type(e).__name__}): {e} — 아무것도 쓰지 않음") from e
        if not isinstance(out, dict):
            raise CoError("Claude 응답이 JSON 객체가 아님 — 아무것도 쓰지 않음")
        return out

    # --- 단계 ---
    def analyze(self, redo=False):
        analysis = self.load()
        _, stale = self.check_order(analysis, "analyze", redo)
        prev = self.step_json("analyze.json") if redo else None
        if prev and prev.get("summary_applied") and analysis.get("summary") == prev.get("output", {}).get("summary"):
            analysis.pop("summary")  # 지난 1차 분석이 채운 요약이면 새 분석으로 다시 채운다
        perf = ctx.performance(self.ref_id, self.db_path)
        user = "\n\n".join(ctx.base_blocks(analysis, perf) + [f"레퍼런스 id: {self.ref_id}. 1차 분석을 하라."])
        out = self.ask(system=ctx.SYSTEM_ANALYZE, user=user, schema=ctx.ANALYZE_SCHEMA, role="neon")
        applied = "summary" not in analysis and bool(out.get("summary"))
        if applied:
            analysis["summary"] = out["summary"]
        text = ctx.render_analysis(out)
        record = {"ref_id": self.ref_id, "generated_at": now_kst(), "performance": perf,
                  "summary_applied": applied, "output": out}
        self.commit(analysis, "analyze", text, {"analyze.json": record}, stale)
        self.say(text, "", f"저장: {rel(self.analysis_path)} (co_analysis.agent_analysis), "
                           f"{rel(self.co_dir / 'analyze.json')}" + (" / summary 채움" if applied else ""))

    def opinion(self, text, redo=False):
        analysis = self.load()
        _, stale = self.check_order(analysis, "opinion", redo)
        self.commit(analysis, "opinion", text, {}, stale)
        self.say(f"사용자 1차 의견 저장: {rel(self.analysis_path)} (co_analysis.user_opinion). 다음: review {self.ref_id}")

    def _history(self, analysis, upto):
        co = analysis["co_analysis"]
        blocks = []
        a = self.step_json("analyze.json")
        blocks.append(ctx.block("에이전트 1차 분석 (구조화)", a["output"]) if a
                      else ctx.block("에이전트 1차 분석", co["agent_analysis"]["text"]))
        blocks.append(ctx.block("사용자 1차 의견 (원문)", co["user_opinion"]["text"]))
        if upto == "decide":
            r = self.step_json("review.json")
            blocks.append(ctx.block("에이전트 검토/반박 (구조화)", r["output"]) if r
                          else ctx.block("에이전트 검토/반박", co["agent_review"]["text"]))
        return blocks

    def review(self, redo=False):
        analysis = self.load()
        _, stale = self.check_order(analysis, "review", redo)
        perf = ctx.performance(self.ref_id, self.db_path)
        user = "\n\n".join(ctx.base_blocks(analysis, perf) + self._history(analysis, "review")
                           + ["사용자 의견의 요점마다 동의/부분 동의/반박과 근거를 내라."])
        out = self.ask(system=ctx.SYSTEM_REVIEW, user=user, schema=ctx.REVIEW_SCHEMA, role="neon")
        text = ctx.render_review(out)
        record = {"ref_id": self.ref_id, "generated_at": now_kst(), "performance": perf, "output": out}
        self.commit(analysis, "review", text, {"review.json": record}, stale)
        self.say(text, "", f"저장: {rel(self.analysis_path)} (co_analysis.agent_review), {rel(self.co_dir / 'review.json')}")

    def decide(self, text, redo=False):
        analysis = self.load()
        _, stale = self.check_order(analysis, "decide", redo)
        files = ctx.knowledge_files()
        perf = ctx.performance(self.ref_id, self.db_path)
        user = "\n\n".join(
            ctx.base_blocks(analysis, perf, knowledge_full=files) + self._history(analysis, "decide")
            + [ctx.block("사용자 최종 결정 (원문, 기준)", text),
               "최종 결정을 지식 DB 패치 제안(entries)으로 옮겨라. 파일 이름: " + ", ".join(files)])
        out = self.ask(system=ctx.SYSTEM_DECIDE, user=user, schema=ctx.PATCH_SCHEMA, role="carbon")
        valid, dropped = validate_entries(out.get("entries") or [], files, self.ref_id)
        patch = {"ref_id": self.ref_id, "generated_at": now_kst(), "applied": False,
                 "note": "제안만. prompts/knowledge/ 적용은 neon 확인 후 별도 이슈로.",
                 "entries": valid, "dropped": dropped}
        self.commit(analysis, "decide", text, {PATCH_FILE: patch}, stale)
        self.say(f"사용자 최종 결정 저장: {rel(self.analysis_path)} (co_analysis.user_decision)",
                 f"지식 패치 제안: {rel(self.co_dir / PATCH_FILE)} — 유효 {len(valid)}건, 버림 {len(dropped)}건")
        for d in dropped:
            self.say(f"  버림: {d['reason']}")
        self.say(f"검토: patch {self.ref_id}")

    def status(self):
        co = self.load().get("co_analysis") or {}
        nxt = next((c for c in ORDER if KEY[c] not in co), None)
        for c in ORDER:
            step = co.get(KEY[c])
            self.say(f"{'완료' if step else '대기'}  {c:<8} {KEY[c]:<15} {step.get('at', '') if step else ''}")
        self.say(f"다음 단계: {nxt} {self.ref_id}" if nxt else "다음 단계: 없음 (4단계 완료)")
        p = self.co_dir / PATCH_FILE
        if p.is_file():
            self.say(f"패치 제안: {rel(p)}")

    def patch(self):
        p = self.step_json(PATCH_FILE)
        if p is None:
            raise CoError(f"패치 제안 없음: {rel(self.co_dir / PATCH_FILE)} — 먼저 decide {self.ref_id}")
        self.say(render_diff(p, ctx.knowledge_files()))


def read_text(a):
    if a.file:
        text = Path(a.file).read_text(encoding="utf-8")
    elif a.text is not None:
        text = a.text
    else:
        raise CoError("TEXT 또는 --file 중 하나가 필요합니다.")
    if not text.strip():
        raise CoError("빈 글은 저장할 수 없습니다.")
    return text


def parse_args(argv):
    p = argparse.ArgumentParser(prog="python -m analyze.co_analysis",
                                description="레퍼런스 공동 분석 (개발 단계 전용, SHORTS_DEV_MODE=1 필요)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd, help_ in (("analyze", "에이전트 1차 분석 (Claude neon)"), ("opinion", "사용자 1차 의견 저장"),
                       ("review", "에이전트 검토/반박 (Claude neon)"),
                       ("decide", "사용자 최종 결정 저장 + 지식 패치 제안 (Claude carbon)"),
                       ("status", "단계 진행 상태"), ("patch", "지식 패치 제안을 diff로 보기 (적용 안 함)")):
        s = sub.add_parser(cmd, help=help_)
        s.add_argument("ref_id", metavar="REF_ID")
        if cmd in ("opinion", "decide"):
            g = s.add_mutually_exclusive_group()
            g.add_argument("text", nargs="?", metavar="TEXT")
            g.add_argument("--file", help="글 파일(UTF-8)")
        if cmd in ORDER:
            s.add_argument("--redo", action="store_true", help="이 단계와 뒤 단계를 지우고 다시")
    return p.parse_args(argv)


def main(argv=None, media_root=None, db_path=None, call=None, out=None, err=None):
    a = parse_args(sys.argv[1:] if argv is None else argv)
    err = err or sys.stderr
    if os.environ.get(DEV_ENV) != "1":
        print(GATE_MSG, file=err)
        return 3
    try:
        s = Session(a.ref_id, media_root=media_root, db_path=db_path, call=call, out=out)
        if a.cmd in ("opinion", "decide"):
            getattr(s, a.cmd)(read_text(a), redo=a.redo)
        elif a.cmd in ORDER:
            getattr(s, a.cmd)(redo=a.redo)
        else:
            getattr(s, a.cmd)()
    except (CoError, OSError, json.JSONDecodeError) as e:
        print(f"오류: {e}", file=err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
