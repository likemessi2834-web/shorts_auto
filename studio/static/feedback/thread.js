/* 피드백 루프 대화(thread) 공용 부품 (#132). 대시보드 노드 '피드백' 탭과 피드백 센터가 같이 쓴다. 빌드·CDN 없음.
   FbThread.box(item, { showJob }) → HTML,  FbThread.bind(root, { refresh, toast, jobOf(item_el) })
   버튼: Claude 응답 받기(Claude 1회) / 반박(→ 다시 응답, Claude 1회) / 동의(+반영 방법) / 반영 실행 / 확인·다시 열기 / 보류 */
(function () {
  "use strict";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const enc = encodeURIComponent;
  const fmt = (t) => (t || "").replace("T", " ").slice(5, 16);
  const ACTIONS = { regenerate: "단계 재생성", patch: "타임라인 패치(3지선다)", wizard_swap: "위자드 후보 교체",
    checklist: "감독 체크리스트 제안", rule_candidate: "규칙 후보(neon 전달)", none: "반영 없음" };
  const ST_CLS = { "열림": "open", "응답함": "answered", "합의": "agreed", "반영 중": "applying", "반영됨(확인 대기)": "wait",
    "닫힘": "closed", "보류": "hold" };
  const STANCE_CLS = { "수용": "ok", "비판": "bad", "보류": "warn" };
  const SRC = { node: "노드", wizard: "위자드", timeline: "3지선다", supervisor: "감독 반대", center: "센터" };
  const KIND = { feedback: "피드백", rebuttal: "반박", agree: "동의", decision: "결정", confirm: "확인", applied: "반영" };
  const busy = new Set();

  const safe = (u) => (/^\/[^/]/.test(u || "") ? esc(u) : "#");
  function results(t) {
    return (t.results || []).map((r) => {
      const label = { wizard_generate: `위자드 ${r.step} 재생성`, wizard_reopen: `위자드 ${r.step} 다시 고르기`,
        wizard_link: `위자드 ${r.step}`, timeline_patch: `패치 ${r.patch_id} r${r.base_revision}→r${r.result_revision}`,
        checklist_proposal: `체크리스트 제안 ${r.proposal_id} (${r.status})`, rule_candidate: `규칙 후보 ${r.id} (${r.status})` }[r.kind] || r.kind;
      return `<a class="fbt-link" href="${safe(r.url)}" target="_blank" rel="noopener">${esc(label)}</a>`;
    }).join(" ");
  }
  function turn(t) {
    if (t.kind === "response") {
      const a = t.proposed_action || {};
      return `<div class="fbt-turn claude"><div class="fbt-h"><b>Claude</b><span class="fbt-st s-${STANCE_CLS[t.stance] || "warn"}">${esc(t.stance)}</span>` +
        `<span class="muted">${esc(fmt(t.at))}</span></div><ul>${(t.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` +
        ((t.counter_points || []).length ? `<div class="fbt-sub">반론</div><ul>${t.counter_points.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : "") +
        (t.how_to_verify ? `<div class="fbt-sub">확인 방법</div><p>${esc(t.how_to_verify)}</p>` : "") +
        ((t.evidence_refs || []).length ? `<div class="fbt-refs">근거 ${t.evidence_refs.map((r) => `<code>${esc(r)}</code>`).join(" ")}` +
          `${(t.unverified_refs || []).length ? ` · <span class="muted">증거 밖 ${t.unverified_refs.map(esc).join(", ")}</span>` : ""}</div>` : "") +
        `<div class="fbt-act">제안: <b>${esc(ACTIONS[a.type] || a.type)}</b>${a.target ? ` · ${esc(a.target)}` : ""}${a.detail ? ` — ${esc(a.detail)}` : ""}</div></div>`;
    }
    const who = t.by === "claude" ? "Claude" : "나";
    let extra = "";
    if (t.kind === "agree" && t.action) extra = ` <span class="muted">→ ${esc(ACTIONS[t.action.type] || t.action.type)}${t.action.target ? " · " + esc(t.action.target) : ""}</span>`;
    if (t.kind === "applied") extra = ` <span class="fbt-st s-${t.ok ? "ok" : "bad"}">${t.ok ? "성공" : "실패"}</span> ${results(t)}`;
    return `<div class="fbt-turn ${t.by}"><div class="fbt-h"><b>${who}</b><span class="muted">${esc(KIND[t.kind] || t.kind)} · ${esc(fmt(t.at))}</span></div>` +
      `<p>${esc(t.text)}${extra}</p></div>`;
  }
  function lastResp(f) { return (f.thread || []).slice().reverse().find((t) => t.kind === "response"); }
  function controls(f) {
    const b = (act, label, cls) => `<button class="mini ${cls || ""}" data-fb-act="${act}"${busy.has(f.id) ? " disabled" : ""}>${label}</button>`;
    const note = (ph) => `<input class="in grow" data-fb="note" data-keep="fbn-${esc(f.id)}" placeholder="${ph}">`;
    switch (f.status) {
      case "열림": return `<div class="row">${b("respond", "Claude 응답 받기", "pri")}${b("hold", "보류")}</div>`;
      case "응답함": {
        const a = (lastResp(f) || {}).proposed_action || { type: "none", target: "", detail: "" };
        return `<div class="row"><textarea class="in grow" rows="2" data-fb="rebut" data-keep="fbr-${esc(f.id)}" placeholder="반박: 근거를 들어 다시 말하기"></textarea>${b("rebut", "반박 → 다시 응답")}</div>` +
          `<div class="row fbt-agree"><select class="in" data-fb="type">${Object.keys(ACTIONS).map((k) => `<option value="${k}"${k === a.type ? " selected" : ""}>${ACTIONS[k]}</option>`).join("")}</select>` +
          `<input class="in" style="width:110px" data-fb="target" value="${esc(a.target)}" placeholder="대상">` +
          `<input class="in grow" data-fb="detail" value="${esc(a.detail)}" placeholder="내용(지시·항목 글)">${b("agree", "동의", "ok")}</div>` +
          `<div class="row">${b("hold", "보류")}</div>`;
      }
      case "합의": return `<div class="row"><span class="small">합의: <b>${esc(ACTIONS[(f.action || {}).type] || "")}</b> ${esc((f.action || {}).target || "")}</span>` +
        `<span class="grow"></span>${b("apply", "반영 실행", "pri")}${b("hold", "보류")}</div>`;
      case "반영 중": return `<div class="row small muted">반영 중… (끝나면 자동으로 바뀜)</div>`;
      case "반영됨(확인 대기)": return `<div class="row">${note("메모(선택)")}${b("confirm", "확인 → 닫기", "ok")}${b("reopen", "다시 열기")}</div>`;
      default: return `<div class="row">${note("다시 여는 이유(선택)")}${b("reopen", "다시 열기")}</div>`;
    }
  }
  function box(f, o) {
    o = o || {};
    if (f.author === "supervisor") {
      return `<div class="box fbt" data-fb-id="${esc(f.id)}" data-fb-job="${esc(f.job_id || o.jobId || "")}"><div class="box-h"><span>` +
        `<span class="fbt-st s-warn">감독 ${esc(f.verdict || "")}</span> ${o.showJob ? `<code>${esc(f.job_id)}</code>` : ""} <span class="muted small">${esc(f.stage)} · ${esc(fmt(f.created_at))}</span></span></div>` +
        `<p class="fb-text">${esc(f.text)}</p></div>`;
    }
    const thread = (f.thread || []).filter((t, i) => !(i === 0 && t.kind === "feedback"));
    const link = f.link || {};
    const linkTxt = link.kind === "wizard" ? `위자드 ${link.step} ${link.action === "swap" ? "교체" : "반려"}`
      : link.kind === "timeline" ? `패치 ${link.patch_id} ${link.action === "reject" ? "거부 사유" : "수정 지시"}` : link.kind === "supervisor" ? `감독 판정 ${link.fb_id} 반대` : "";
    return `<div class="box fbt st-${ST_CLS[f.status] || "open"}" data-fb-id="${esc(f.id)}" data-fb-job="${esc(f.job_id || o.jobId || "")}">` +
      `<div class="box-h"><span><span class="fbt-status">${esc(f.status)}</span> <span class="fbt-src">${esc(SRC[f.source] || f.source)}</span>` +
      `${o.showJob ? ` <code>${esc(f.job_id)}</code>` : ""} <span class="muted small">${esc(f.stage)} · ${esc(fmt(f.created_at))}</span></span>` +
      `${linkTxt ? `<span class="small muted">${esc(linkTxt)}</span>` : ""}` +
      `${link.kind === "timeline" ? ` <a class="small" href="/studio/${encodeURIComponent(f.job_id || o.jobId || "")}/review${link.variant ? "?variant=" + encodeURIComponent(link.variant) : ""}">검토 화면 →</a>` : ""}</div>` +
      `<p class="fb-text">${esc(f.text)}</p>${thread.length ? `<div class="fbt-thread">${thread.map(turn).join("")}</div>` : ""}${controls(f)}</div>`;
  }

  async function send(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    let j = null;
    try { j = await r.json(); } catch (e) { /* 본문 없음 */ }
    if (!r.ok) throw new Error(j && j.detail ? (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)) : `HTTP ${r.status}`);
    return j;
  }
  const OK = { respond: "Claude 응답 받음", rebut: "반박 → Claude 다시 응답", agree: "합의", apply: "반영 실행", confirm: "닫음", reopen: "다시 열림", hold: "보류" };
  function bind(root, opts) {
    root.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-fb-act]");
      if (!b || b.disabled) return;
      const el = b.closest("[data-fb-id]"), id = el.dataset.fbId, job = el.dataset.fbJob || (opts.jobId && opts.jobId());
      const v = (k) => { const x = el.querySelector(`[data-fb="${k}"]`); return x ? x.value.trim() : ""; };
      const base = `/jobs/${enc(job)}/notes/feedback/${enc(id)}`, act = b.dataset.fbAct;
      busy.add(id); b.disabled = true; b.textContent = act === "respond" || act === "rebut" ? "Claude 응답 기다리는 중…" : "처리 중…";
      try {
        if (act === "rebut") {
          if (!v("rebut")) throw new Error("반박 내용을 적어 주세요");
          await send(`${base}/rebut`, { text: v("rebut") });
          await send(`${base}/respond`);
        } else if (act === "agree") {
          await send(`${base}/agree`, { action: { type: v("type"), target: v("target"), detail: v("detail") } });
        } else if (act === "respond" || act === "apply") {
          await send(`${base}/${act}`);
        } else {
          await send(`${base}/${act}`, { note: v("note") });
        }
        opts.toast(OK[act] || "완료");
      } catch (e) { opts.toast(e.message, true); }
      busy.delete(id);
      await opts.refresh();
    });
  }
  window.FbThread = { box, bind, ACTIONS, ST_CLS, SRC };
})();
