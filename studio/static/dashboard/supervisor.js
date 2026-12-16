/* 감독 에이전트 (#129): 노드 감독 배지, 상세 패널 '감독' 탭, 그래프 위 '감독 에이전트' 카드(점선)와 감독 패널(RSI·체크리스트·개선안).
   전역 Supervisor. 의존: Graph. 빌드·CDN 없음. Claude 호출은 버튼으로만(검토 1회·개선안 1회). */
(function () {
  "use strict";
  const { esc, fmtTime } = window.Graph;
  const enc = encodeURIComponent;
  const ID = "supervisor";
  const COST = "Claude(Opus) 1회 호출 · 약 $0.05~0.25 · 수십 초 걸림 · 자동 실행 없음";
  const VCLS = { "통과": "ok", "주의": "warn", "반려": "bad" };
  const EYE = '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  let opts = { ctx: () => ({}), refresh: () => {}, toast: () => {} };
  const busy = new Set();
  let extra = { checklist: null, proposals: null };

  // ---------- HTTP ----------
  async function send(method, url, body) {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    let j = null;
    try { j = await r.json(); } catch (e) { /* 본문 없음 */ }
    if (!r.ok) throw new Error(j && j.detail ? (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)) : `HTTP ${r.status}`);
    return j;
  }
  const getJSON = (url) => send("GET", url);

  async function load(state) { // dashboard.refresh()가 부른다
    const sup = { rsi: null, reviews: [] };
    const jobs = state.mode === "job" && state.jobId;
    const [rsi, rv] = await Promise.all([getJSON("/supervisor/rsi").catch(() => null),
      jobs ? getJSON(`/jobs/${enc(state.jobId)}/supervisor`).catch(() => null) : null]);
    sup.rsi = rsi; sup.reviews = (rv && rv.reviews) || [];
    if (state.selected === ID) await loadExtra();
    return sup;
  }
  async function loadExtra() {
    const [cl, pr] = await Promise.all([getJSON("/supervisor/checklist").catch(() => null), getJSON("/supervisor/proposals").catch(() => null)]);
    extra = { checklist: cl, proposals: pr };
  }

  // ---------- 노드 배지 ----------
  const supItems = (node) => ((node.notes && node.notes.feedback) || []).filter((f) => f.author === "supervisor")
    .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""));
  function badge(node, mode) {
    if (mode !== "job") return "";
    const last = supItems(node)[0];
    const v = last && last.verdict;
    return `<span class="badge b-sup v-${VCLS[v] || "none"}" title="${v ? `감독 ${esc(v)} · ${esc(fmtTime(last.created_at))}` : "감독 판정 없음"}">감독 ${esc(v || "–")}</span>`;
  }

  // ---------- 그래프 카드 + 점선 ----------
  const pct = (r) => (r == null ? "–" : `${Math.round(r * 100)}%`);
  function drawNode(nodesEl, layer, sup) {
    const els = [...nodesEl.querySelectorAll(".node")];
    if (!els.length) return;
    const x0 = Math.min(...els.map((e) => e.offsetLeft)), x1 = Math.max(...els.map((e) => e.offsetLeft + e.offsetWidth));
    const o = (sup.rsi && sup.rsi.overall) || {};
    const card = document.createElement("div");
    card.className = `node sup-node${opts.ctx().selected === ID ? " sel" : ""}`;
    card.dataset.id = ID;
    card.style.left = `${(x0 + x1) / 2 - 140}px`; card.style.top = "-250px";
    card.innerHTML = `<div class="head"><div class="icon" style="background:#5b6170">${EYE}</div>
      <div><div class="step">감독 · RSI</div><div class="title">감독 에이전트</div></div></div>
      <div class="meta"><span class="pill ${o.agreement_rate == null ? "p-wait" : o.agreement_rate >= 0.7 ? "p-done" : "p-err"}">동의율 ${pct(o.agreement_rate)}</span>
      <span class="time">체크리스트 v${esc(sup.rsi ? sup.rsi.checklist_version : "?")}</span></div>
      <div class="summary">판정 ${o.reviews || 0} · 놓친 문제 ${o.misses || 0} · 과잉 지적 ${o.over_flags || 0}</div>
      <div class="chips">${sup.rsi && sup.rsi.pending ? `<span class="chip c-run">대기 제안 ${sup.rsi.pending}</span>` : ""}
      ${sup.rsi && sup.rsi.neon ? `<span class="chip">neon 전달 ${sup.rsi.neon}</span>` : ""}</div>`;
    nodesEl.appendChild(card);
    const cx = card.offsetLeft + card.offsetWidth / 2, cy = card.offsetTop + card.offsetHeight;
    layer.insertAdjacentHTML("afterbegin", els.map((e) => {
      const tx = e.offsetLeft + e.offsetWidth / 2, ty = e.offsetTop - 2, my = (cy + ty) / 2;
      return `<path class="edge sup" d="M${cx},${cy} C${cx},${my} ${tx},${my} ${tx},${ty}"/>`;
    }).join(""));
  }

  // ---------- 노드 '감독' 탭 ----------
  const vtag = (v) => `<span class="tag v-${VCLS[v] || "none"}">${esc(v || "–")}</span>`;
  const SEV = { "높음": "bad", "중간": "warn", "낮음": "none" };
  function reviewBox(f, rv, latest) {
    const reacts = (f.reactions || []).map((r) => `<div class="small"><span class="tag ${r.kind === "agree" ? "v-ok" : "v-bad"}">${r.kind === "agree" ? "동의" : "반대"}</span>` +
      `${esc(r.note || "")} <span class="muted">${esc(fmtTime(r.at))}</span></div>`).join("");
    let body = `<p class="fb-text">${esc(f.text)}</p>`;
    if (rv) {
      body = `<ul class="sv-list">${rv.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` +
        (rv.issues.length ? `<div class="sv-issues">${rv.issues.map((i) => `<div class="sv-issue"><span class="tag v-${SEV[i.severity]}">${esc(i.severity)}</span>` +
          `<b>${esc(i.what)}</b><div class="small muted">위치 <code>${esc(i.where)}</code>${i.where_unverified ? " · 증거 밖(확인 필요)" : ""}</div>` +
          `<div class="small">→ ${esc(i.suggestion)}</div></div>`).join("")}</div>` : "") +
        (rv.missing_evidence.length ? `<p class="small reason">근거 없음: ${esc(rv.missing_evidence.join(", "))}</p>` : "") +
        `<details class="sv-checked"${latest ? " open" : ""}><summary>체크리스트 ${rv.checked.length}항목 (v${esc(rv.checklist_version)})</summary>` +
        rv.checked.map((c) => `<div class="small"><span class="tag c-${c.result === "충족" ? "ok" : c.result === "미흡" ? "bad" : "none"}">${esc(c.result)}</span>` +
          `<code>${esc(c.item)}</code> ${esc(c.note)}</div>`).join("") + "</details>";
    }
    return `<div class="box sv-box v-${VCLS[f.verdict] || "none"}"><div class="box-h"><span>${vtag(f.verdict)}` +
      `<span class="small muted">${esc(fmtTime(f.created_at))}${rv ? ` · 확신도 ${Math.round(rv.confidence * 100)}%` : ""}</span></span>` +
      `${latest ? `<span class="small muted">최신</span>` : ""}</div>${body}${reacts ? `<div class="sec-mini">${reacts}</div>` : ""}
      <div class="row"><input class="in grow" data-keep="sv-note-${esc(f.id)}" placeholder="메모(선택): 왜 동의/반대?">
      <button class="mini ok" data-act="sv-react" data-kind="agree" data-id="${esc(f.id)}">동의</button>
      <button class="mini danger" data-act="sv-react" data-kind="disagree" data-id="${esc(f.id)}">반대</button></div></div>`;
  }
  function tab(node, ctx) {
    const items = supItems(node);
    const byFb = {};
    ((ctx.sup && ctx.sup.reviews) || []).forEach((r) => { byFb[r.fb_id] = r; });
    const key = `${ctx.jobId}/${node.id}`, running = busy.has(key);
    const st = ctx.sup && ctx.sup.rsi && ctx.sup.rsi.stages[node.id];
    return `<div class="sec"><h4>감독 검토</h4><div class="row"><button class="mini pri" data-act="sv-run"${running ? " disabled" : ""}>` +
      `${running ? "검토 중…" : "감독 검토 실행"}</button>${st && st.reviews ? `<span class="small muted">이 단계 동의율 ${pct(st.agreement_rate)} · 놓침 ${st.misses} · 과잉 ${st.over_flags}</span>` : ""}</div>
      <p class="small muted">${COST}. 증거(결과물·첨부·열린 피드백)에 있는 것만 판단하고, 없으면 '근거 없음'으로 표시합니다.</p></div>
      <div class="sec"><h4>판정 ${items.length}건 (최근 순)</h4>${items.map((f, i) => reviewBox(f, byFb[f.id], i === 0)).join("") ||
      `<p class="muted">아직 감독 판정이 없습니다.</p>`}</div>`;
  }

  // ---------- 감독 패널 ----------
  function panel(head, body, ctx) {
    const rsi = (ctx.sup && ctx.sup.rsi) || { overall: {}, stages: {}, cases: [] }, o = rsi.overall;
    const labels = ctx.labels || {};
    head.innerHTML = `<div class="icon" style="background:#5b6170">${EYE}</div><div><div class="title">감독 에이전트</div>` +
      `<div class="small muted">단계별 검수 판정과 감독 자체 RSI(동의율·놓친 문제·과잉 지적)</div>` +
      `<div class="row small" style="margin-top:6px"><span class="pill ${o.agreement_rate == null ? "p-wait" : "p-done"}">동의율 ${pct(o.agreement_rate)}</span>` +
      `<span class="muted">판정 ${o.reviews || 0} · 놓침 ${o.misses || 0} · 과잉 ${o.over_flags || 0}</span></div></div>` +
      `<button class="panel-close" title="닫기" data-close>×</button>`;
    const rows = Object.entries(rsi.stages).filter(([, m]) => m.reviews || m.misses).map(([s, m]) =>
      `<tr><td>${esc(labels[s] || s)}</td><td>${m.reviews}</td><td>${pct(m.agreement_rate)}</td><td>${m.agree}/${m.disagree}</td>` +
      `<td class="${m.misses ? "hot" : ""}">${m.misses}</td><td class="${m.over_flags ? "hot" : ""}">${m.over_flags}</td></tr>`).join("");
    const metrics = rows ? `<table class="sv-table"><thead><tr><th>단계</th><th>판정</th><th>동의율</th><th>동의/반대</th><th>놓침</th><th>과잉</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<p class="muted">아직 판정이 없습니다. job 화면에서 노드를 열고 '감독' 탭에서 검토를 실행하세요.</p>`;
    const cases = (rsi.cases || []).slice(0, 8).map((c) => `<div class="box"><div class="box-h"><span class="small">${esc(c.kind)}</span>` +
      `<span class="small muted">${esc(labels[c.stage] || c.stage)} · ${esc(c.job)}</span></div>` +
      `<div class="small muted">감독(${esc(c.verdict)}): ${esc(c.supervisor_text.split("\n")[0])}</div>` +
      (c.user_note ? `<div class="small">사용자: ${esc(c.user_note)}</div>` : "") + "</div>").join("");
    const pr = (extra.proposals && extra.proposals.items) || [];
    const prop = (p, buttons) => `<div class="box sv-prop"><div class="box-h"><span><span class="tag t-rb">${esc(p.target)}</span>` +
      `${esc(labels[p.stage] || p.stage)} · ${esc({ add: "추가", edit: "수정", remove: "삭제" }[p.action])}${p.item_id ? ` <code>${esc(p.item_id)}</code>` : ""}</span>` +
      `<span class="small muted">${esc(p.status)}</span></div><p class="fb-text">${esc(p.text)}</p><p class="small muted">왜: ${esc(p.why)}</p>` +
      (p.decision_note ? `<p class="small">메모: ${esc(p.decision_note)}</p>` : "") + (buttons ? `<div class="row">
      <input class="in grow" data-keep="sv-pnote-${esc(p.id)}" placeholder="메모(선택)">${buttons(p)}</div>` : "") + "</div>";
    const pending = pr.filter((p) => p.status === "대기").map((p) => prop(p, (q) =>
      `<button class="mini pri" data-act="sv-approve" data-id="${esc(q.id)}">승인·반영</button><button class="mini danger" data-act="sv-reject" data-id="${esc(q.id)}">거절</button>`)).join("");
    const neon = pr.filter((p) => p.status === "neon 전달").map((p) => prop(p, (q) =>
      `<button class="mini" data-act="sv-reject" data-id="${esc(q.id)}">닫기</button>`)).join("");
    const done = pr.filter((p) => p.status === "승인" || p.status === "거절").slice(-5).reverse().map((p) => prop(p)).join("");
    const cl = extra.checklist;
    const clHtml = cl ? Object.entries(cl.stages).map(([s, items]) => `<details class="sv-cl"><summary>${esc(labels[s] || s)} <span class="muted small">${items.length}/${cl.max_items}</span></summary>` +
      items.map((it) => `<div class="small"><code>${esc(it.id)}</code> ${esc(it.text)} <span class="muted">(${esc(it.source || "")})</span></div>`).join("") + "</details>").join("") +
      `<details class="sv-cl"><summary>changelog ${cl.changelog.length}줄</summary>${cl.changelog.slice().reverse().map((c) =>
        `<div class="small">v${esc(c.version)} ${esc(c.change)} <span class="muted">${esc(fmtTime(c.at))}</span></div>`).join("")}</details>` : `<p class="muted">불러오는 중…</p>`;
    body.innerHTML = `<div class="sec"><h4>단계별 지표</h4>${metrics}
      <p class="small muted">동의율 = 동의 ÷ (동의+반대), 판정마다 마지막 반응 1개. 놓침 = 통과 뒤 사용자가 직접 잡은 피드백 + 통과에 반대. 과잉 = 주의·반려에 반대.</p></div>
      <div class="sec"><h4>체크리스트 개선안</h4><div class="row"><button class="mini pri" data-act="sv-propose"${busy.has("propose") ? " disabled" : ""}>` +
      `${busy.has("propose") ? "요청 중…" : "개선안 받기"}</button><span class="small muted">${COST}</span></div>
      <p class="small muted">승인한 것만 체크리스트에 반영(버전 +1). prompts/·docs/ 정본 쪽 제안은 'neon 전달'로만 남습니다.</p>
      ${pending || `<p class="muted">대기 중인 제안 없음</p>`}</div>
      <div class="sec"><h4>neon 전달 ${pr.filter((p) => p.status === "neon 전달").length}건</h4>${neon || `<p class="muted">없음</p>`}</div>
      <div class="sec"><h4>사례 (최근)</h4>${cases || `<p class="muted">없음</p>`}</div>
      <div class="sec"><h4>체크리스트 v${esc(cl ? cl.version : "?")}${cl && !cl.stored ? " (기본값)" : ""}</h4>${clHtml}</div>
      ${done ? `<div class="sec"><h4>결정된 제안 (최근)</h4>${done}</div>` : ""}`;
  }

  // ---------- 동작 ----------
  async function run(key, fn, ok) {
    busy.add(key); opts.redraw();
    try { await fn(); opts.toast(ok); } catch (e) { opts.toast(e.message, true); }
    busy.delete(key);
    if (opts.ctx().selected === ID) await loadExtra();
    await opts.refresh();
  }
  async function onClick(ev) {
    const b = ev.target.closest("[data-act^='sv-']");
    if (!b || b.disabled) return;
    const c = opts.ctx(), id = b.dataset.id, box = b.closest(".box");
    const note = (k) => { const el = box && box.querySelector(`[data-keep="${k}"]`); return el ? el.value.trim() : ""; };
    switch (b.dataset.act) {
      case "sv-run":
        if (!c.jobId || !c.stage) return;
        return run(`${c.jobId}/${c.stage}`, () => send("POST", `/jobs/${enc(c.jobId)}/supervisor/${enc(c.stage)}/review`), `${c.label} 감독 검토 완료`);
      case "sv-react":
        return run(`react-${id}`, () => send("POST", `/jobs/${enc(c.jobId)}/notes/feedback/${enc(id)}/reactions`,
          { kind: b.dataset.kind, note: note(`sv-note-${id}`) }), b.dataset.kind === "agree" ? "동의 기록" : "반대 기록");
      case "sv-propose": return run("propose", () => send("POST", "/supervisor/rsi/propose"), "개선안 받음");
      case "sv-approve":
        return run(`p-${id}`, () => send("POST", `/supervisor/proposals/${enc(id)}/approve`, { note: note(`sv-pnote-${id}`) }), "체크리스트에 반영");
      case "sv-reject":
        return run(`p-${id}`, () => send("POST", `/supervisor/proposals/${enc(id)}/reject`, { note: note(`sv-pnote-${id}`) }), "닫음");
      default:
    }
  }

  function init(o) {
    opts = o;
    document.getElementById("panel").addEventListener("click", onClick);
  }

  window.Supervisor = { ID, init, load, loadExtra, badge, drawNode, tab, panel };
})();
