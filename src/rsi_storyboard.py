"""v1.3.0-w1 사전 확정 스토리보드: 소재·타겟 확정 직후 제목 A~D·대본 A~D를 만들고 storyboard.html에서 고른 뒤 그 값으로 렌더한다.

흐름(사람이 고르는 단계가 있어 3단계 명령):
  1) 생성:  python src/rsi_storyboard.py make  --brief <00_topic_brief.json> --account ch2_pro [--target "..."] --out <폴더>
            → <폴더>/storyboard.json + storyboard.html (브라우저로 열어 고름)
  2) 선택:  storyboard.html 하단 [선택 완료] → selection.json 저장(다운로드) → <폴더>에 둔다
  3) 적용:  python src/rsi_storyboard.py apply --out <폴더> [--selection <selection.json>]
            - 제목·대본 중 E(마음에 드는 게 없음)가 있으면 그 항목만 사유를 반영해 새 A~D로 다시 만들고 HTML을 갱신한다(종료 코드 6).
            - 둘 다 A~D면 고른 제목·대본 그대로 01_script.json을 확정 → gate1·자동점검·qa-critic(85+) → producer.
              렌더: python src/pipeline.py ... 또는 기존 렌더 함수로 01_script.json 그대로.

확장형: STEPS 목록의 enabled만 켜면 2주차(소스화면·자막/모션)·3주차(음성·효과음) 섹션을 같은 틀에 붙인다.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rsi_llm as L  # noqa: E402
import rsi_loop_a as A  # noqa: E402

ROOT = L.ROOT
KEYS = ["A", "B", "C", "D"]
STEPS = [  # (id, 이름, 활성, 예정)
    ("title", "1. 제목", True, ""), ("script", "2. 대본", True, ""),
    ("visual", "3. 소스화면", False, "2주차 예정"), ("voice", "4. 음성", False, "3주차 예정"),
    ("sfx", "5. 효과음", False, "3주차 예정"), ("caption", "6. 자막/모션", False, "2주차 예정"),
]
STR = {"type": "string"}
STRS = {"type": "array", "items": STR}
BEAT = A.SCRIPT_SCHEMA["properties"]["beats"]["items"]
EFFECT = {"type": "object", "additionalProperties": False, "required": ["id", "name", "why"],
          "properties": {"id": STR, "name": STR, "why": STR}}
TITLE = {"type": "object", "additionalProperties": False, "required": ["key", "title", "effect_id", "effect_name", "ref_ids"],
         "properties": {"key": {"type": "string", "enum": KEYS}, "title": STR, "effect_id": STR, "effect_name": STR,
                        "ref_ids": STRS}}
SCRIPT = {"type": "object", "additionalProperties": False,
          "required": ["key", "title_key", "structure", "expected_tone", "skeleton_id", "effects", "ref_ids", "beats"],
          "properties": {"key": {"type": "string", "enum": KEYS}, "title_key": {"type": "string", "enum": KEYS},
                         "structure": {"type": "string", "enum": A.STRUCTURES},
                         "expected_tone": {"type": "string", "enum": ["haeyo", "eumseum", "banmal"]},
                         "skeleton_id": STR, "effects": STRS, "ref_ids": STRS,
                         "beats": {"type": "array", "items": BEAT}}}
TITLES_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["selected_effects", "titles"],
                 "properties": {"selected_effects": {"type": "array", "items": EFFECT},
                                "titles": {"type": "array", "items": TITLE}}}
SCRIPTS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["scripts"],
                  "properties": {"scripts": {"type": "array", "items": SCRIPT}}}
FINAL_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["packaging", "banner_title", "legacy_meta"],
                "properties": {"packaging": A.SCRIPT_SCHEMA["properties"]["packaging"],
                               "banner_title": STR, "legacy_meta": A.SCRIPT_SCHEMA["properties"]["legacy_meta"]}}


def _sys() -> str:
    return L.skill_text("shorts-director", "common/01_readability_audio.md", "common/02_hook_bank_50.md",
                        "references/04_ref_title_triggers.md", "references/05_ref_script_patterns.md")


def _ctx(brief: Dict[str, Any], target: str, account: str) -> str:
    return (f"{A.now_context()}\n계정: {account}\n타겟 고객층: {target or brief.get('target_audience') or '미지정'}\n"
            f"00_topic_brief.json:\n{json.dumps(brief, ensure_ascii=False, indent=2)}")


def gen_titles(brief, target, account, reason: str = "", prev: Optional[List[Dict]] = None) -> Dict[str, Any]:
    ask = (_ctx(brief, target, account) + "\n\n[v1.3.0-w1 동적 Top 4] 고정 틀을 쓰지 말고, 04_ref_title_triggers.md의 심리 효과 중 "
           "이 소재·타겟에 가장 맞는 4개를 골라 selected_effects에 적고(why에 고른 이유), 각 효과로 후킹 제목 1개씩 A~D를 만들어라. "
           "effect_id·effect_name은 라이브러리의 ID·이름 그대로, ref_ids는 그 효과의 근거 레퍼런스 영상 ID(라이브러리에 있는 것만). "
           "제목은 brief의 확인된 사실만 쓰고 20자 안팎, 영상이 실제로 답하는 약속만(DEC-077).")
    if reason:
        ask += (f"\n\n[재생성] 사용자가 이전 후보 A~D를 모두 거절함. 사유: {reason}\n이전 후보(같은 것 반복 금지):\n"
                + json.dumps(prev or [], ensure_ascii=False, indent=2))
    return L.call_json(_sys(), ask, TITLES_SCHEMA, max_tokens=8000)


def gen_scripts(brief, target, account, titles: List[Dict], effects: List[Dict], reason: str = "",
                prev: Optional[List[Dict]] = None) -> Dict[str, Any]:
    st = brief["recommended_structure"]
    sys_p = _sys() + "\n\n" + L.skill_text("shorts-director", f"structures/{st}.md")
    ask = (_ctx(brief, target, account) + "\n\n제목 A~D:\n" + json.dumps(titles, ensure_ascii=False, indent=2)
           + "\n선별된 심리 효과:\n" + json.dumps(effects, ensure_ascii=False, indent=2)
           + "\n\n[v1.3.0-w1] 대본 A~D를 만들어라. 대본 X는 제목 X와 1:1로 연동된다(title_key=X, 그 제목의 약속을 대본이 실제로 회수). "
             "05_ref_script_patterns.md의 전개 뼈대(skeleton_id)·이탈 방지 장치·호흡·구어체 어휘를 반영하고, effects에 쓴 장치 ID, "
             "ref_ids에 근거 레퍼런스 ID(라이브러리에 있는 것만). 기본 구조는 brief의 recommended_structure이되 뼈대에 맞으면 다른 구조도 가능. "
             "품질 규칙: 사실은 brief 안에서만, 전문 용어는 [정의→비교군→수치] 3단, 한 대본 안 어미 통일, visual은 [CLIP:]/[PHOTO:]/[AI_IMG:] "
             "중 하나로 시작(1 비트 1 태그), [AI_IMG] 비트에 '보세요/이렇게' 금지, 비트마다 ending_tone·transition_pause_ms.")
    if reason:
        ask += (f"\n\n[재생성] 사용자가 이전 대본 A~D를 모두 거절함. 사유: {reason}\n이전 대본(같은 것 반복 금지):\n"
                + json.dumps(prev or [], ensure_ascii=False, indent=2))
    out = L.call_json(sys_p, ask, SCRIPTS_SCHEMA, max_tokens=32000)
    g1 = A._gate1()
    for s in out["scripts"]:  # 후보마다 결정론 점검 결과를 카드에 띄운다(LLM 채점은 확정본만)
        av = {"beats": s["beats"], "structure": s["structure"], "expected_tone": s["expected_tone"],
              "title": next((t["title"] for t in titles if t["key"] == s["title_key"]), ""), "banner_title": "",
              "packaging": {}, "legacy_meta": {}}
        g = g1.run_gate1_check(av)
        s["checks"] = {"gate1": g["status"], "gate1_errors": g["errors"], "automation": A.automation_check(av)}
    return out


# ---------------------------------------------------------------- HTML
CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#16181d;--sub:#5b6170;--line:#d9dde5;--accent:#2f6fed;--ok:#1a8a4a;--bad:#c0392b;--tag:#eef2fb}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1c1f24;--ink:#e9ebef;--sub:#a2a8b5;--line:#2e333b;--accent:#6b9bff;--ok:#43c07a;--bad:#ff6b5e;--tag:#232a38}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Malgun Gothic","Apple SD Gothic Neo",sans-serif}
header{position:sticky;top:0;background:var(--card);border-bottom:1px solid var(--line);padding:14px 20px;z-index:5}
h1{font-size:18px;margin:0 0 6px}.meta{color:var(--sub);font-size:13px}.meta b{color:var(--ink)}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}nav span{padding:4px 10px;border-radius:999px;font-size:12px;border:1px solid var(--line)}
nav .on{background:var(--accent);color:#fff;border-color:var(--accent)}nav .off{color:var(--sub)}
main{max-width:1200px;margin:0 auto;padding:16px 20px 120px}h2{font-size:16px;margin:28px 0 10px}
.effects{color:var(--sub);font-size:13px;margin-bottom:10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.card{background:var(--card);border:2px solid var(--line);border-radius:12px;padding:14px;cursor:pointer;display:block}
.card:hover{border-color:var(--accent)}.card input[type=radio]{margin-right:6px}
.card.sel{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 25%,transparent)}
.key{font-weight:700;color:var(--accent)}.ttl{font-size:16px;font-weight:700;margin:6px 0}
.tag{display:inline-block;background:var(--tag);border-radius:6px;padding:1px 7px;margin:2px 4px 2px 0;font-size:12px;color:var(--sub)}
.ok{color:var(--ok)}.bad{color:var(--bad)}
ol.beats{padding-left:18px;margin:8px 0 0}ol.beats li{margin-bottom:6px}.vis{color:var(--sub);font-size:12px}
.scripts .grid{grid-template-columns:repeat(auto-fill,minmax(340px,1fr))}
textarea{width:100%;min-height:70px;margin-top:8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);padding:8px;font:inherit}
footer{position:fixed;bottom:0;left:0;right:0;background:var(--card);border-top:1px solid var(--line);padding:12px 20px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:10px 18px;font:inherit;font-weight:700;cursor:pointer}
#msg{color:var(--sub);font-size:13px}pre{white-space:pre-wrap;font-size:12px;color:var(--sub);margin:0}
@media (max-width:600px){header,main,footer{padding-left:16px;padding-right:16px}}
"""

JS = """
const SB = window.__SB__;
function mark(name){document.querySelectorAll('[data-g="'+name+'"]').forEach(c=>c.classList.toggle('sel',c.querySelector('input').checked));}
document.querySelectorAll('input[type=radio]').forEach(r=>r.addEventListener('change',()=>mark(r.name)));
function pick(name){const r=document.querySelector('input[name="'+name+'"]:checked');return r?r.value:null;}
function done(){
  const t=pick('title'), s=pick('script'), msg=document.getElementById('msg');
  if(!t||!s){msg.textContent='제목과 대본을 각각 하나씩 골라 주세요.';return;}
  const sel={topic:SB.topic,target:SB.target,created_at:new Date().toISOString(),
    title:{choice:t,reason:t==='E'?document.getElementById('title_reason').value.trim():''},
    script:{choice:s,reason:s==='E'?document.getElementById('script_reason').value.trim():''},
    future:{visual:null,voice:null,sfx:null,caption:null}};
  if((t==='E'&&!sel.title.reason)||(s==='E'&&!sel.script.reason)){msg.textContent='E를 고르면 재생성 사유를 적어 주세요.';return;}
  const txt=JSON.stringify(sel,null,2);
  try{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:'application/json'}));
      a.download='selection.json';document.body.appendChild(a);a.click();a.remove();}catch(e){}
  try{navigator.clipboard.writeText(txt);}catch(e){}
  document.getElementById('out').textContent=txt;
  msg.textContent='selection.json을 저장했습니다(클립보드에도 복사). 이 폴더에 두고 Claude에게 "선택 완료"라고 말해 주세요: '+SB.folder;
}
document.querySelectorAll('textarea').forEach(t=>['focus','click','input'].forEach(ev=>t.addEventListener(ev,()=>{const g=t.id.replace('_reason','');const r=document.querySelector('input[name="'+g+'"][value="E"]');r.checked=true;mark(g);})));
document.getElementById('done').addEventListener('click',done);
"""


def _e(s: Any) -> str:
    return html.escape(str(s))


def render_html(sb: Dict[str, Any], path: Path) -> Path:
    titles = {t["key"]: t for t in sb["titles"]}
    nav = "".join(f'<span class="{"on" if on else "off"}">{_e(n)}{"" if on else " · " + _e(soon)}</span>'
                  for _, n, on, soon in STEPS)
    eff = " · ".join(f'{_e(x["id"])} {_e(x["name"])}' for x in sb["selected_effects"])
    tcards = "".join(
        f'<label class="card" data-g="title"><input type="radio" name="title" value="{k}"><span class="key">{k}</span>'
        f'<div class="ttl">{_e(t["title"])}</div><span class="tag">{_e(t["effect_id"])} {_e(t["effect_name"])}</span>'
        + "".join(f'<span class="tag">{_e(r)}</span>' for r in t["ref_ids"]) + "</label>"
        for k, t in titles.items())
    scards = ""
    for s in sb["scripts"]:
        c = s.get("checks", {})
        chk = (f'<span class="{"ok" if c.get("gate1") == "PASS" and not c.get("automation") else "bad"}">'
               f'규칙점검 {"통과" if c.get("gate1") == "PASS" and not c.get("automation") else "주의"}</span>')
        beats = "".join(f'<li>{_e(b["narration"])}<div class="vis">{_e(b["visual"][:90])}</div></li>' for b in s["beats"])
        tt = titles.get(s["title_key"], {}).get("title", "")
        scards += (f'<label class="card" data-g="script"><input type="radio" name="script" value="{s["key"]}"><span class="key">{s["key"]}</span> {chk}'
                   f'<div class="ttl">↔ 제목 {s["title_key"]}: {_e(tt)}</div>'
                   f'<span class="tag">{_e(s["structure"])}</span><span class="tag">{_e(s["skeleton_id"])}</span>'
                   + "".join(f'<span class="tag">{_e(x)}</span>' for x in s["effects"])
                   + "".join(f'<span class="tag">{_e(r)}</span>' for r in s["ref_ids"])
                   + f'<ol class="beats">{beats}</ol></label>')
    ecard = lambda g: (f'<label class="card" data-g="{g}"><input type="radio" name="{g}" value="E"><span class="key">E</span>'
                       f'<div class="ttl">후보에 마음에 드는 게 없음</div><textarea id="{g}_reason" placeholder="재생성 사유(예: 너무 자극적, 숫자를 앞으로 등)"></textarea></label>')
    data = {"topic": sb["topic"], "target": sb["target"], "folder": str(path.parent)}
    doc = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>쇼츠 스토리보드</title><style>{CSS}</style></head><body>
<header><h1>쇼츠 스토리보드 <span class="meta">v1.3.0-w1 · 생성 {_e(sb["created_at"])} · 라운드 제목 {sb["round"]["title"]} / 대본 {sb["round"]["script"]}</span></h1>
<div class="meta">[소재] <b>{_e(sb["topic"])}</b><br>[타겟 고객층] <b>{_e(sb["target"].split(" — ")[0])}</b> · 계정 {_e(sb["account"])}</div><nav>{nav}</nav></header>
<main><h2>1. 제목 — 하나 고르기</h2><div class="effects">이 소재·타겟용으로 고른 심리 효과 4개: {eff}</div>
<div class="grid">{tcards}{ecard("title")}</div>
<section class="scripts"><h2>2. 대본 — 하나 고르기 (대본 X는 제목 X와 연동, 다른 제목과 섞어 골라도 됨)</h2><div class="grid">{scards}{ecard("script")}</div></section>
<h2>선택값 미리보기</h2><pre id="out">아직 선택 완료 전</pre></main>
<footer><button id="done">선택 완료</button><span id="msg">제목·대본을 하나씩 고른 뒤 누르세요. selection.json이 저장됩니다.</span></footer>
<script>window.__SB__={json.dumps(data, ensure_ascii=False)};{JS}</script></body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path


# ---------------------------------------------------------------- commands
def make(brief_path: Path, account: str, target: str, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    target = target or brief.get("target_audience", "")
    if target:
        brief["target_audience"] = target
    A._write(out / "00_topic_brief.json", brief)
    t = gen_titles(brief, target, account)
    s = gen_scripts(brief, target, account, t["titles"], t["selected_effects"])
    sb = {"version": "v1.3.0-w1", "created_at": A.dt.datetime.now(A.KST).strftime("%Y-%m-%d %H:%M"), "topic": brief["topic"],
          "target": target or "미지정", "account": account, "round": {"title": 1, "script": 1},
          "selected_effects": t["selected_effects"], "titles": t["titles"], "scripts": s["scripts"], "history": []}
    A._write(out / "storyboard.json", sb)
    return render_html(sb, out / "storyboard.html")


def apply(out: Path, sel_path: Optional[Path]) -> int:
    sb = json.loads((out / "storyboard.json").read_text(encoding="utf-8"))
    sel = json.loads((sel_path or out / "selection.json").read_text(encoding="utf-8"))
    brief = json.loads((out / "00_topic_brief.json").read_text(encoding="utf-8"))
    tc, sc = sel["title"]["choice"], sel["script"]["choice"]
    if tc == "E" or sc == "E":
        sb["history"].append({"selection": sel, "titles": sb["titles"], "scripts": sb["scripts"]})
        if tc == "E":
            t = gen_titles(brief, sb["target"], sb["account"], sel["title"]["reason"], sb["titles"])
            sb["titles"], sb["selected_effects"] = t["titles"], t["selected_effects"]
            sb["round"]["title"] += 1
        if sc == "E" or tc == "E":  # 제목이 바뀌면 1:1 연동을 위해 대본도 새 제목에 맞춰 다시 만든다
            reason = sel["script"]["reason"] if sc == "E" else "제목 후보가 바뀌어 새 제목에 맞춘 대본이 필요함"
            sb["scripts"] = gen_scripts(brief, sb["target"], sb["account"], sb["titles"], sb["selected_effects"],
                                        reason, sb["scripts"])["scripts"]
            sb["round"]["script"] += 1
        A._write(out / "storyboard.json", sb)
        p = render_html(sb, out / "storyboard.html")
        print(f"[재생성] 새 후보로 storyboard.html 갱신: {p}")
        return 6
    title = next(t for t in sb["titles"] if t["key"] == tc)
    script = next(s for s in sb["scripts"] if s["key"] == sc)
    fin = L.call_json(_sys(), _ctx(brief, sb["target"], sb["account"]) + "\n\n확정 제목: " + title["title"]
                      + "\n확정 대본 비트:\n" + json.dumps(script["beats"], ensure_ascii=False, indent=2)
                      + "\n\n확정된 제목·대본은 바꾸지 말고, 이 대본에 맞는 packaging·banner_title(2줄, \\n)·legacy_meta만 만들어라. "
                        "고정 댓글은 brief의 확인된 사실만.", FINAL_SCHEMA, max_tokens=8000)
    av = {"packaging": fin["packaging"], "title": title["title"], "banner_title": fin["banner_title"],
          "structure": script["structure"], "expected_tone": script["expected_tone"], "retry_count": 0,
          "beats": script["beats"], "legacy_meta": fin["legacy_meta"],
          "storyboard": {"title": tc, "script": sc, "effect": title["effect_id"], "skeleton": script["skeleton_id"]}}
    g = A._gate1().run_gate1_check(av)
    auto = A.automation_check(av)
    print("gate1", g["status"], g["errors"], "| automation", auto or "PASS")
    A._write(out / "01_script.json", av)
    if g["status"] != "PASS" or auto:
        qa = {"decision": "FAIL", "actionable_fixes": ["[gate1/자동점검] " + e for e in g["errors"] + auto],
              "kill_switches_triggered": [], "scores": {"total_100": 0}}
    else:
        qa = A.critic(brief, av)
        A._write(out / "02_qa_report.json", qa)
    print("qa-critic", qa["decision"], qa["scores"]["total_100"])
    # 고른 제목은 고정하고 대본만 지적대로 최대 2번 고쳐 다시 채점(Loop A retry 2회와 같은 규칙)
    beats_schema = {"type": "object", "additionalProperties": False, "required": ["beats"],
                    "properties": {"beats": {"type": "array", "items": BEAT}}}
    for retry in range(1, A.MAX_RETRY + 1):
        if qa["decision"] == "PASS":
            break
        fixes = qa["actionable_fixes"] + [f"[Kill-Switch] {k}" for k in qa["kill_switches_triggered"]]
        sys_p = _sys() + "\n\n" + L.skill_text("shorts-director", f"structures/{av['structure']}.md")
        rev = L.call_json(sys_p, _ctx(brief, sb["target"], sb["account"])
                          + "\n\n사용자가 고른 제목(바꾸지 말 것): " + title["title"]
                          + "\n반려된 대본 비트:\n" + json.dumps(av["beats"], ensure_ascii=False, indent=2)
                          + "\n\n수정 지시 — 이 지시만 정확히 반영해 비트를 다시 써라. 제목의 약속 유지, 사실은 brief 안에서만, "
                            "visual 태그 규칙·어미 통일·전문 용어 3단 유지:\n- " + "\n- ".join(fixes),
                          beats_schema, max_tokens=16000)
        av["beats"], av["retry_count"] = rev["beats"], retry
        g = A._gate1().run_gate1_check(av)
        auto = A.automation_check(av)
        A._write(out / "01_script.json", av)
        print(f"retry {retry}: gate1", g["status"], g["errors"][:2], "| automation", auto or "PASS")
        if g["status"] != "PASS" or auto:
            qa = {"decision": "FAIL", "actionable_fixes": ["[gate1/자동점검] " + e for e in g["errors"] + auto],
                  "kill_switches_triggered": [], "scores": {"total_100": 0}}
            continue
        qa = A.critic(brief, av, fixes)
        A._write(out / "02_qa_report.json", qa)
        print(f"retry {retry}: qa-critic", qa["decision"], qa["scores"]["total_100"])
    if qa["decision"] != "PASS":
        print("고쳐 써도 85점 미만 — 지적:\n- " + "\n- ".join(qa["actionable_fixes"]))
        return 3
    import rsi_producer
    rsi_producer.run(out)
    print(f"확정 완료: {out / '01_script.json'} (이 값 그대로 렌더)")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--brief", required=True)
    m.add_argument("--account", required=True)
    m.add_argument("--target", default="")
    m.add_argument("--out", required=True)
    a2 = sub.add_parser("apply")
    a2.add_argument("--out", required=True)
    a2.add_argument("--selection")
    r = sub.add_parser("html")
    r.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "make":
        print(make(Path(a.brief), a.account, a.target, Path(a.out)))
    elif a.cmd == "apply":
        sys.exit(apply(Path(a.out), Path(a.selection) if a.selection else None))
    else:
        sb = json.loads((Path(a.out) / "storyboard.json").read_text(encoding="utf-8"))
        print(render_html(sb, Path(a.out) / "storyboard.html"))


if __name__ == "__main__":
    main()
