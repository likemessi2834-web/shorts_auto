/* 순차 위자드 화면 (#95). GET /jobs/{id}/wizard/flow를 읽어 그리고, 바뀌면 SSE(/events?job_id=)로 다시 읽는다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const JOB = decodeURIComponent(location.pathname.split("/").filter(Boolean)[1] || "");
  const api = (p) => `/jobs/${encodeURIComponent(JOB)}/wizard${p}`;
  const enc = encodeURIComponent;
  let data = null, view = null, genLog = [];

  const STATE_CLS = { "선택 완료": "done", "완료": "done", "후보 준비": "ready", "재생성": "regen", "스타일 바꾸기": "restyle" };
  const stateLabel = (s) => s.state || "생성 전";

  function toast(msg, bad) {
    const t = $("toast");
    t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => { t.className = "toast"; }, 3200);
  }

  async function call(method, url, body) {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `${r.status}`);
    return j;
  }

  async function load(step) {
    try {
      data = await call("GET", api("/flow") + (step ? `?step=${enc(step)}` : ""));
      view = data.step.step;
      render();
    } catch (e) {
      $("stage").innerHTML = `<div class="banner err"><div class="grow">불러오지 못함: ${esc(e.message)}</div></div>`;
    }
  }
  const reload = () => load(view);

  // ---------- 왼쪽 단계 목록 ----------
  function nav() {
    let h = "", grp = null;
    data.overview.steps.forEach((s) => {
      if (s.group !== grp) { grp = s.group; h += `<div class="grp">${esc(grp)}</div>`; }
      const cls = s.state === null ? "none" : STATE_CLS[s.state] || "";
      h += `<button class="step${s.step === view ? " cur" : ""}${s.locked ? " locked" : ""}" data-go="${esc(s.step)}"` +
        ` title="${esc(s.locked ? "앞 단계를 먼저 끝내야 함" : stateLabel(s))}">` +
        `<i class="dot ${cls}"></i><span class="nm">${esc(s.step)}</span>` +
        (s.stale ? `<span class="flag stale">다시 확인</span>` : "") +
        (s.optional && !s.done ? `<span class="flag opt">선택</span>` : "") +
        (s.locked ? `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>` : "") +
        `</button>`;
    });
    $("steps").innerHTML = h;
  }

  // ---------- 미리보기 ----------
  function previews(files) {
    const h = (files || []).map((f) => {
      if (f.kind === "audio") return `<audio controls preload="none" src="${esc(f.url)}"></audio>`;
      if (f.kind === "image") return `<img alt="${esc(f.name)}" src="${esc(f.url)}">`;
      if (f.kind === "video") return `<video controls muted preload="metadata" src="${esc(f.url)}"></video>`;
      return "";
    }).join("");
    const links = (files || []).filter((f) => f.kind === "text" || f.kind === "file")
      .map((f) => `<a class="small" target="_blank" href="${esc(f.url)}">${esc(f.name)}</a>`).join(" · ");
    return (h ? `<div class="prev">${h}</div>` : "") + (links ? `<div class="small muted">파일: ${links}</div>` : "");
  }

  function dataView(d) {
    if (!d || typeof d !== "object") return d ? `<p class="small muted">${esc(String(d).slice(0, 300))}</p>` : "";
    let h = "";
    if (Array.isArray(d.lines)) h += `<ol class="lines">${d.lines.slice(0, 8).map((l) => `<li>${l.voice ? `<b>${esc(l.voice)}</b> ` : ""}${esc(l.text)}</li>`).join("")}` +
      `${d.lines.length > 8 ? `<li class="muted">… ${d.lines.length - 8}줄 더</li>` : ""}</ol>`;
    const desc = d.description || d.desc || d.why || d.reason;
    if (desc) h += `<p class="reason">${esc(desc)}</p>`;
    return h;
  }

  function cand(c, s, mode) {
    const pick = c.agent_pick;
    const btn = mode === "pick" ? `<button class="btn primary" data-act="accept">수락</button>`
      : `<button class="btn sm" data-act="choose" data-id="${esc(c.id)}">이 후보로 교체</button>`;
    return `<div class="card${pick ? " pick" : ""}"><div class="card-h"><span class="ttl">${esc(c.label)}</span>` +
      `${pick ? `<span class="badge">에이전트 추천</span>` : ""}<span class="small muted">${esc(c.id)}</span></div>` +
      (pick && s.reason ? `<p class="reason">추천 이유: ${esc(s.reason)}</p>` : "") +
      dataView(c.data) + previews(c.files) + `<div class="row">${btn}</div></div>`;
  }

  function histHtml(s) {
    const hist = (s.history || []).map((h) => `<div><span class="tag t-${esc(h.action)}">${esc(h.action)}</span>r${h.round} 추천 '${esc(h.agent_pick.label)}'` +
      `${h.chosen ? ` → '${esc(h.chosen.label)}'` : ""} <span class="muted">${esc((h.at || "").replace("T", " ").slice(0, 16))}</span></div>`).join("");
    const rej = (s.rejections || []).map((r, i) => `<div>반려 ${i + 1}: ${esc(r)}</div>`).join("");
    return (hist || rej) ? `<h3>수락·교체·반려 기록</h3><div class="hist">${hist}${rej}</div>` : "";
  }

  function genButton(s, label) {
    const busy = !!(data.generation && data.generation.running);
    return `<button class="btn primary" data-act="generate" ${busy ? "disabled" : ""}>${esc(label)}</button>`;
  }

  // ---------- 단계별 본문 ----------
  function elementBody(s) {
    const st = s.state;
    if (st === "후보 준비") {
      const pick = s.candidates.find((c) => c.agent_pick);
      const alts = s.candidates.filter((c) => !c.agent_pick);
      let h = pick ? cand(pick, s, "pick") : `<div class="banner info"><div class="grow">추천(1순위)이 없음 — 아래에서 골라 주세요</div></div>`;
      if (alts.length) h += `<h3>다른 후보 ${alts.length}개</h3><input id="swapReason" class="swap-reason" placeholder="교체 이유(선택) — 적으면 피드백 센터에서 Claude와 이야기할 수 있음">` +
        `<div class="alts">${alts.map((c) => cand(c, s, "alt")).join("")}</div>`;
      if (!s.candidates.length) h += `<p class="empty">후보 파일이 없음</p>`;
      const left = s.max_round - s.round;
      h += `<details class="rej"><summary>전부 마음에 안 듦 — 반려하기 ${left > 0 ? `(재생성 ${left}회 남음)` : "(다음 반려는 스타일 바꾸기)"}</summary>` +
        `<textarea id="reason" placeholder="반려 사유(필수): 예) 너무 잔잔함, 더 경쾌하게"></textarea>` +
        `<div class="row"><button class="btn danger" data-act="reject">반려</button></div></details>`;
      return h;
    }
    if (st === "선택 완료") {
      return `<div class="card sel"><div class="card-h"><span class="ttl">${esc(s.selected.label)}</span><span class="badge g">선택 완료</span>` +
        `<span class="small muted">${esc(s.selected.id)}</span></div>${previews(s.selected_files)}` +
        `<div class="row"><button class="btn" data-act="next">다음 단계로</button>` +
        `<button class="btn ghost" data-act="reopen">다시 고르기</button></div></div>`;
    }
    if (st === "스타일 바꾸기") {
      return `<div class="banner err"><div class="grow"><b>스타일 바꾸기</b> — 재생성 한도(${s.max_round}회) 뒤에도 반려됨. ` +
        `레퍼런스·반려 사유·과거 선택으로 새 브리프를 쓰고 새 후보를 만든다.</div>${genButton(s, "스타일 바꾸기 실행")}</div>`;
    }
    const msg = st === "재생성" ? `반려 사유를 반영해 다시 만든다 (라운드 ${s.round}/${s.max_round}).`
      : s.reopened_from ? `다시 고르는 중 — 이전 선택: '${esc(s.reopened_from.label)}'. 후보를 다시 만든다.`
        : st === null ? "아직 요소가 없음 — 기획 단계에서 만들어진다." : "아직 후보가 없음.";
    return `<div class="banner info"><div class="grow">${msg}</div>${genButton(s, st === "재생성" ? "다시 생성" : "후보 생성")}</div>`;
  }

  function sourceBody(s) {
    const cur = s.source ? `<div class="card sel"><div class="card-h"><span class="ttl">${esc(s.source.title)}</span><span class="badge g">연결됨</span></div>` +
      `<div class="small muted">카드 ${esc(s.source.inbox_id)} · ${esc(s.source.url)}</div></div>`
      : s.material ? `<div class="card sel"><div class="card-h"><span class="ttl">${esc(s.material.title)}</span><span class="badge g">플랜 소재</span></div>` +
        `<div class="small muted">${s.material.kind === "inbox" ? "인박스 카드 " + esc(s.material.id) : "직접 입력"}</div></div>`
        : `<div class="banner info"><div class="grow">아직 소재가 없음 — 아래 인박스 카드에서 고르세요.</div></div>`;
    const cards = (s.inbox || []).map((i) => `<div class="card"><div class="card-h"><span class="ttl">${esc(i.title)}</span>` +
      `<span class="small muted">${esc(i.source)}</span></div><div class="small muted">${esc((i.keywords || []).join(", "))}</div>` +
      `<div class="row"><button class="btn sm" data-act="source" data-id="${esc(i.id)}">이 카드로</button></div></div>`).join("");
    return cur + `<div class="row"><button class="btn" data-act="next">다음 단계로</button></div>` +
      `<h3>인박스 카드 (최근 ${(s.inbox || []).length}개)</h3><div class="alts">${cards || `<p class="empty">인박스가 비어 있음</p>`}</div>`;
  }

  function planBody(s) {
    const p = s.plan;
    if (!p) return `<div class="banner info"><div class="grow">전개 플랜이 없음 — 소재로 플랜과 훅·제목·상단 캡션 후보를 만든다.</div>${genButton(s, "플랜 만들기")}</div>`;
    const st = p.structure || {};
    return `<div class="card sel"><div class="card-h"><span class="ttl">${esc(p.format)} · ${esc(st.name)}</span><span class="badge g">플랜 있음</span></div>` +
      `<dl class="kv"><dt>소재</dt><dd>${esc((p.material || {}).title)}</dd><dt>구성 이유</dt><dd>${esc(st.reason)}</dd></dl>` +
      `<ol class="lines">${(p.beats || []).map((b) => `<li>${esc(b.name)} <span class="muted">${b.start_s}–${b.end_s}초</span></li>`).join("")}</ol>` +
      `<div class="row"><button class="btn" data-act="next">다음 단계로</button>${genButton(s, "플랜 다시 만들기")}</div></div>`;
  }

  function renderBody(s) {
    return (s.files && s.files.length ? `<div class="card sel"><div class="card-h"><span class="ttl">렌더 ${s.files.length}개</span></div>${previews(s.files)}` +
      `<p class="small muted">9:16 프리뷰에서 영상을 보고 승인·수정·거부(3지선다)와 B버전 만들기를 합니다.</p></div>`
      : `<div class="banner info"><div class="grow">아직 렌더가 없음 — 음성 정렬 → 믹스 → 540x960 미리보기 렌더.</div></div>`) +
      `<div class="row">${genButton(s, s.files && s.files.length ? "다시 렌더" : "미리보기 렌더")}` +
      `<a class="btn primary" href="/studio/${enc(JOB)}/review">검토하기 →</a>` +
      `<a class="btn ghost" href="/dashboard#job=${enc(JOB)}">대시보드에서 보기</a></div>`;
  }

  function render() {
    const ov = data.overview, s = data.step;
    $("jobId").textContent = JOB;
    $("dashLink").href = `/dashboard#job=${enc(JOB)}`;
    const names = ov.steps.map((x) => x.step), i = names.indexOf(view);
    $("progressTop").textContent = `${i + 1} / ${ov.total} 단계 · 갈 수 있는 곳: ${ov.reach}`;
    history.replaceState(null, "", `/studio/${enc(JOB)}?step=${enc(view)}`);
    nav();
    let h = `<h2>${esc(s.step)}</h2><div class="sub"><span class="pill">${esc(s.group)}</span>` +
      `<span class="pill ${STATE_CLS[s.state] || ""}">${esc(stateLabel(s))}</span>` +
      (s.kind === "element" && s.round ? `<span class="pill regen">재생성 ${s.round}/${s.max_round}</span>` : "") +
      (s.optional ? `<span class="pill">건너뛸 수 있음</span>` : "") + `</div>`;
    if (ov.status === "완료") h += `<div class="banner info"><div class="grow">완료된 job — 보기만 할 수 있음</div></div>`;
    if (s.stale) h += `<div class="banner warn"><div class="grow"><b>다시 확인</b> — 앞 단계 '${esc(s.stale.because)}'이(가) 바뀌었음. ` +
      `지금 선택이 아직 맞는지 확인하세요(자동으로 다시 만들지 않음).</div><button class="btn sm" data-act="recheck">확인함, 그대로 둠</button></div>`;
    h += s.kind === "element" ? elementBody(s) : s.step === "소재" ? sourceBody(s) : s.step === "기획" ? planBody(s) : renderBody(s);
    if (s.kind === "element") h += histHtml(s);
    if (s.step === "음성") h += `<div class="banner info"><div class="grow">쓸 목소리는 보이스 라이브러리에서 등록·미리듣기 할 수 있음.</div><a class="btn sm" href="/voices" target="_blank" rel="noopener">보이스 관리</a></div>`;
    $("stage").innerHTML = h;
    genBanner();
    const next = ov.steps[i + 1];
    $("prevBtn").disabled = i <= 0;
    $("nextBtn").disabled = !next || next.locked;
    $("nextBtn").title = next && next.locked ? "앞 단계를 먼저 끝내야 함" : "";
    $("footInfo").textContent = next ? `다음: ${next.step}${next.locked ? " (잠김)" : ""}` : "마지막 단계";
  }

  function genBanner() {
    const g = data.generation || {}, el = $("gen");
    if (g.running) {
      el.className = "gen"; el.hidden = false;
      el.innerHTML = `<span class="spin"></span><b>${esc(g.running)}</b> 생성 중 · ${esc(genLog[genLog.length - 1] || "시작")}`;
    } else if (g.last && g.last.step === view) {
      el.className = "gen " + (g.last.status === "error" ? "err" : "ok"); el.hidden = false;
      el.innerHTML = `${g.last.status === "error" ? "생성 실패" : "생성 완료"}: ${esc(g.last.message)}` +
        (g.last.stale_marked && g.last.stale_marked.length ? ` · 다시 확인 표시: ${esc(g.last.stale_marked.join(", "))}` : "");
    } else el.hidden = true;
  }

  // ---------- 동작 ----------
  async function go(step) {
    try { await call("POST", api("/go"), { step }); await load(step); } catch (e) { toast(e.message, true); }
  }

  async function act(a, el) {
    const st = enc(view);
    try {
      if (a === "accept") { await call("POST", api(`/${st}/accept`)); toast("추천 수락 → 다음 단계"); return load(); }
      if (a === "choose") {
        const reason = (($("swapReason") || {}).value || "").trim();
        const r = await call("POST", api(`/${st}/choose`), { id: el.dataset.id, reason: reason || null });
        toast(r.feedback_id ? "후보 교체 → 다음 단계 · 교체 이유는 피드백 센터로" : "후보 교체 → 다음 단계"); fbNeeds(); return load();
      }
      if (a === "reject") {
        const reason = ($("reason").value || "").trim();
        if (!reason) return toast("반려 사유를 적어 주세요", true);
        const r = await call("POST", api(`/${st}/reject`), { reason });
        toast((r.restyle ? "반려 → 스타일 바꾸기" : "반려 → 재생성") + " · 사유는 피드백 센터에서 Claude 검토 가능"); fbNeeds(); return reload();
      }
      if (a === "reopen") { await call("POST", api(`/${st}/reopen`)); toast("다시 고르기: 후보를 다시 만드세요"); return reload(); }
      if (a === "recheck") { await call("POST", api(`/${st}/recheck`)); return reload(); }
      if (a === "generate") { genLog = []; await call("POST", api(`/${st}/generate`), { options: {} }); return reload(); }
      if (a === "next") { const n = data.overview.steps[data.overview.steps.findIndex((x) => x.step === view) + 1]; if (n) return go(n.step); }
      if (a === "source") {
        const day = JOB.slice(-10), channel = JOB.slice(0, -11);
        const r = await call("POST", `/inbox/${enc(el.dataset.id)}/to-job`, { channel, date: day });
        toast(r.stale_marked.length ? `소재 연결 · 다시 확인: ${r.stale_marked.join(", ")}` : "소재 연결됨"); return reload();
      }
    } catch (e) { toast(e.message, true); }
  }

  document.addEventListener("click", (ev) => {
    const g = ev.target.closest("[data-go]");
    if (g) { if (g.classList.contains("locked")) toast("건너뛰기 불가 — 앞 단계를 먼저 끝내야 함", true); else go(g.dataset.go); return; }
    const b = ev.target.closest("[data-act]");
    if (b && !b.disabled) act(b.dataset.act, b);
  });
  $("prevBtn").onclick = () => { const i = data.overview.steps.findIndex((x) => x.step === view); if (i > 0) go(data.overview.steps[i - 1].step); };
  $("nextBtn").onclick = () => act("next");

  // ---------- 피드백 센터 버튼(#132) ----------
  $("fbCenter").href = `/feedback/center?job=${enc(JOB)}`;
  async function fbNeeds() {
    try {
      const r = await call("GET", `/feedback?needs_me=true&author=user&job=${enc(JOB)}`);
      $("fbNeeds").textContent = r.count; $("fbNeeds").hidden = !r.count;
    } catch (e) { /* 개수는 없어도 된다 */ }
  }

  // ---------- SSE ----------
  function live() {
    const es = new EventSource(`/events?job_id=${enc(JOB)}`), dot = $("live");
    es.onopen = () => { dot.className = "live on"; dot.querySelector("span").textContent = "실시간"; };
    es.onerror = () => { dot.className = "live off"; dot.querySelector("span").textContent = "끊김(재연결 중)"; };
    let t = null;
    const later = () => { clearTimeout(t); t = setTimeout(reload, 150); };
    es.addEventListener("wizard", (m) => {
      const e = JSON.parse(m.data);
      if (e.action === "generate") {
        if (e.message) genLog.push(e.message);
        if (e.phase === "done") toast(`${e.step} 생성 완료`);
        if (e.phase === "error") toast(`${e.step} 생성 실패: ${e.message}`, true);
        if (e.phase === "progress" && data) { data.generation = { running: e.step, last: null }; return genBanner(); }
      }
      later();
    });
    ["element", "job"].forEach((type) => es.addEventListener(type, later));
    es.addEventListener("feedback", fbNeeds);
  }

  const want = new URLSearchParams(location.search).get("step");
  (async () => {
    await load();
    if (want && data && want !== view) {
      const s = data.overview.steps.find((x) => x.step === want);
      if (s && !s.locked) await go(want); else if (s) toast(`'${want}'은(는) 아직 잠김 — 갈 수 있는 곳: ${data.overview.reach}`, true);
    }
    live();
    fbNeeds();
  })();
})();
