/* 제작 흐름 대시보드 본체 (#126): job 고르기·전체 보기, 데이터 읽기, SSE 실시간 갱신. 첨부·피드백·서랍(#128)은 notes.js, 감독(#129)은 supervisor.js.
   화면은 전 과정 지도(#143, map.js): 지도 노드를 누르면 그 노드의 기록 단계(stage = 예전 11칸 노드)로 상세·첨부·피드백·감독 탭을 연다. */
(function () {
  "use strict";
  const G = window.Graph, Panel = window.Panel, Notes = window.Notes, Sup = window.Supervisor, FM = window.FlowMap;
  const $ = (id) => document.getElementById(id);
  const OVERVIEW = "__overview__";
  const SSE_TYPES = ["job", "element", "timeline", "wizard", "capture", "selection", "inbox", "note", "supervisor", "feedback"];

  const state = { mode: "job", jobId: null, data: null, jobs: [], selected: null, tab: "detail", sup: { rsi: null, reviews: [] } };
  const world = $("world"), rows = $("mapRows");
  const panel = $("panel"), picker = $("picker"), empty = $("empty");

  async function getJSON(url) {
    const r = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
    if (!r.ok) throw new Error(`${url} → ${r.status}`);
    return r.json();
  }

  // ---------- job 목록 ----------
  async function loadJobs() {
    const list = await getJSON("/jobs");
    list.sort((a, b) => (b.id.slice(-10) + b.id).localeCompare(a.id.slice(-10) + a.id));
    state.jobs = list;
    const keep = picker.value;
    picker.innerHTML = `<option value="${OVERVIEW}">전체 보기 · 최근 job ${list.length}개</option>` +
      list.map((j) => `<option value="${G.esc(j.id)}">${G.esc(j.id)} · ${G.esc(j.status)}</option>`).join("");
    if (keep) picker.value = keep;
    return list;
  }

  function fromHash() {
    const h = decodeURIComponent(location.hash.replace(/^#/, ""));
    if (h === "overview") return OVERVIEW;
    if (h.startsWith("job=")) return h.slice(4);
    return null;
  }

  // ---------- 그리기 ----------
  async function refresh() {
    try {
      if (state.mode === "overview") {
        state.data = await getJSON("/flow/overview?limit=20");
      } else if (state.jobId) {
        state.data = await getJSON(`/flow/jobs/${encodeURIComponent(state.jobId)}`);
      } else {
        state.data = null;
      }
      state.sup = await Sup.load(state);
    } catch (e) {
      showEmpty(`불러오지 못함: ${e.message}`);
      return;
    }
    draw();
  }

  function showEmpty(msg) {
    empty.hidden = !msg;
    empty.textContent = msg || "";
  }

  const mapNode = (id) => state.data && state.data.map && state.data.map.nodes.find((n) => n.id === id);
  const legacy = (id) => state.data && state.data.nodes.find((n) => n.id === id);

  // 지도 카드 배지: 기록 단계가 있는 노드만 첨부·열린 피드백·감독 (#128·#129)
  function badge(m) {
    if (state.mode !== "job" || !m.stage) return "";
    const n = legacy(m.stage), c = (n && n.notes && n.notes.counts) || {};
    let h = Sup.badge(n || {}, "job");
    if (c.attachments) h += `<span class="badge b-att" title="첨부 ${c.attachments}개">${Notes.IC.clip}${c.attachments}</span>`;
    if (c.feedback_open) h += `<span class="badge b-fb" title="열린 피드백 ${c.feedback_open}개">${Notes.IC.chat}${c.feedback_open}</span>`;
    return `<div class="badges">${h}</div>`;
  }

  function draw() {
    const d = state.data;
    if (!d || !d.map) { rows.innerHTML = ""; $("wireLayer").innerHTML = ""; showEmpty(d ? "" : "job이 없습니다. 위자드에서 job을 만들면 여기에 흐름이 나타납니다."); return; }
    showEmpty(state.mode === "overview" && !d.total ? "최근 job이 없습니다." : "");
    FM.render(world, d, { mode: state.mode, selected: state.selected, badge });
    if (state.selected) openPanel(state.selected, false);
  }
  const redrawWires = () => state.data && state.data.map && FM.drawWires(world, state.data.map, { mode: state.mode });

  const labels = () => Object.fromEntries(((state.data && state.data.nodes) || []).map((n) => [n.id, n.label]));
  function mark(id) { rows.querySelectorAll(".mn").forEach((el) => el.classList.toggle("sel", el.dataset.id === id)); }
  function openSupervisor(user, from) {
    state.selected = from || Sup.ID;
    mark(state.selected);
    $("panelTabs").hidden = true;
    const scroll = $("panelBody").scrollTop;
    Panel.keepInputs($("panelBody"), () => Sup.panel($("panelHead"), $("panelBody"), { sup: state.sup, labels: labels() }));
    if (!user) $("panelBody").scrollTop = scroll;
    panel.classList.add("open");
    if (user) Sup.loadExtra().then(() => { if (state.selected === (from || Sup.ID)) openSupervisor(false, from); });
  }

  function openPanel(id, user) {
    if (id === Sup.ID) return openSupervisor(user);
    let m = mapNode(id);
    if (!m) return;
    if (m.link === "panel:supervisor") return openSupervisor(user, id); // 자동 검사·감독 에이전트 → 감독 패널
    state.selected = id;
    mark(id);
    const scroll = $("panelBody").scrollTop;
    const base = legacy(m.stage);
    if (m.id === "dir" && base && base.detail && base.detail.wizard && base.detail.wizard.current) {
      m = { ...m, link: `/studio/{job}?step=${encodeURIComponent(base.detail.wizard.current)}` }; // 위자드가 머문 연출 요소로
    }
    const mapHtml = FM.infoHtml(m, state.mode === "job" ? state.jobId : null);
    if (state.mode === "overview") {
      const ov = (state.data.nodes || []).find((n) => n.id === m.stage);
      const st = state.data.map.statuses || {};
      const node = { id: m.id, label: m.label, counts: m.counts, here: m.here, feedback_open: ov ? ov.feedback_open : 0, map: m, mapHtml };
      const cur = state.data.map.current || {};
      const jobs = (state.data.jobs || []).map((j) => ({ ...j, statuses: st[j.id] || {}, current: cur[j.id] || null }));
      Panel.show(panel, $("panelHead"), $("panelBody"), node, { mode: "overview", jobs, tab: "detail" }, $("panelTabs"));
    } else if (base) {
      const node = { ...base, label: m.label, status: m.status, summary: m.summary, map: m, mapHtml };
      Panel.show(panel, $("panelHead"), $("panelBody"), node,
        { mode: "job", jobId: state.jobId, jobs: [], tab: state.tab, sup: state.sup }, $("panelTabs"));
    } else {
      $("panelTabs").hidden = true;
      FM.simplePanel($("panelHead"), $("panelBody"), m, { jobId: state.jobId });
      panel.classList.add("open");
    }
    if (!user) $("panelBody").scrollTop = scroll;
    Notes.redrawDrawer();
  }

  function closePanel() {
    state.selected = null;
    Panel.hide(panel);
    mark(null);
    Notes.redrawDrawer();
  }

  async function choose(value, push) {
    if (value === OVERVIEW) { state.mode = "overview"; state.jobId = null; }
    else { state.mode = "job"; state.jobId = value; }
    picker.value = value || OVERVIEW;
    if (push) history.replaceState(null, "", value === OVERVIEW ? "#overview" : `#job=${encodeURIComponent(value)}`);
    closePanel();
    await refresh();
  }

  // ---------- 이벤트 ----------
  rows.addEventListener("click", (ev) => {
    const el = ev.target.closest(".mn");
    if (el) openPanel(el.dataset.id, true);
  });
  panel.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-close]")) closePanel();
    const link = ev.target.closest("[data-job]");
    if (link) choose(link.dataset.job, true);
    const p = ev.target.closest("[data-mappanel]");
    if (p && p.dataset.mappanel === "supervisor") openSupervisor(true);
    if (p && p.dataset.mappanel === "drawer") Notes.openDrawer(true);
  });
  $("panelTabs").addEventListener("click", (ev) => {
    const t = ev.target.closest("[data-tab]");
    if (t && state.selected) { state.tab = t.dataset.tab; openPanel(state.selected, true); $("panelBody").scrollTop = 0; }
  });
  // 기록 단계가 있는 지도 카드에 파일을 끌어 놓으면 그 단계에 첨부 (job 화면)
  const dropTarget = (ev) => {
    const el = ev.target.closest(".mn"), m = el && mapNode(el.dataset.id);
    return el && m && m.stage && m.link !== "panel:supervisor" && state.mode === "job" ? el : null;
  };
  rows.addEventListener("dragover", (ev) => {
    const el = dropTarget(ev);
    if (!el || ![...ev.dataTransfer.types].includes("Files")) return;
    ev.preventDefault();
    rows.querySelectorAll(".mn.dropping").forEach((n) => n !== el && n.classList.remove("dropping"));
    el.classList.add("dropping");
  });
  rows.addEventListener("dragleave", (ev) => { const el = ev.target.closest(".mn"); if (el && !el.contains(ev.relatedTarget)) el.classList.remove("dropping"); });
  rows.addEventListener("drop", (ev) => {
    const el = dropTarget(ev);
    if (!el || !ev.dataTransfer.files.length) return;
    ev.preventDefault();
    el.classList.remove("dropping");
    state.tab = "attach";
    openPanel(el.dataset.id, true);
    Notes.uploadToNode(ev.dataTransfer.files);
  });
  // 빈 곳에 떨어뜨린 파일로 브라우저가 페이지를 떠나지 않게
  window.addEventListener("dragover", (ev) => ev.preventDefault());
  window.addEventListener("drop", (ev) => ev.preventDefault());
  picker.addEventListener("change", () => choose(picker.value, true));
  $("reload").addEventListener("click", async () => { await loadJobs(); await refresh(); });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { if (Notes.drawerOpen()) Notes.openDrawer(false); else closePanel(); }
  });
  let rz = null;
  window.addEventListener("resize", () => { cancelAnimationFrame(rz); rz = requestAnimationFrame(redrawWires); });
  if (window.ResizeObserver) new ResizeObserver(() => { cancelAnimationFrame(rz); rz = requestAnimationFrame(redrawWires); }).observe(rows);
  window.addEventListener("hashchange", () => {
    const want = fromHash();
    if (want && want !== (state.mode === "overview" ? OVERVIEW : state.jobId)) choose(want, false);
  });

  Notes.init({
    ctx: () => {
      const job = state.mode === "job" && state.jobId, m = job && mapNode(state.selected);
      return { jobId: job || null, stage: m && m.stage ? m.stage : null, label: m ? m.label : "" };
    },
    refresh: () => refresh(),
  });
  Sup.init({
    ctx: () => ({ ...Notes.ctxNow(), selected: state.selected }),
    refresh: () => refresh(), toast: Notes.toast, redraw: () => state.selected && openPanel(state.selected, false),
  });

  FM.legend($("legend"));

  // ---------- SSE 실시간 ----------
  let timer = null, jobsDirty = false;
  function schedule(reloadJobs) {
    jobsDirty = jobsDirty || reloadJobs;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (jobsDirty) { jobsDirty = false; await loadJobs().catch(() => {}); }
      await refresh();
    }, 250);
  }

  function connect() {
    const live = $("live");
    const es = new EventSource("/events");
    es.onopen = () => { live.className = "live on"; live.lastChild.textContent = "실시간"; };
    es.onerror = () => { live.className = "live off"; live.lastChild.textContent = "다시 연결 중"; };
    for (const t of SSE_TYPES) {
      es.addEventListener(t, (msg) => {
        let ev = {};
        try { ev = JSON.parse(msg.data); } catch (e) { return; }
        const newJob = ev.type === "job";
        if (ev.type === "note" && !ev.job_id) { Notes.reloadLibrary(); return schedule(false); }
        if (ev.type === "supervisor") return schedule(false); // 동의율·제안은 job과 상관없이 바뀐다
        if (ev.type === "feedback") needs(); // 센터 버튼 개수(#132)
        if (state.mode === "overview") return schedule(newJob);
        if (ev.job_id === state.jobId || ev.type === "inbox") return schedule(newJob);
        if (newJob) schedule(true);
      });
    }
  }

  // 피드백 센터 버튼의 '내 결정 필요' 개수(#132)
  async function needs() {
    try {
      const r = await fetch("/feedback?needs_me=true&author=user").then((x) => x.json());
      const b = $("fbNeeds"); b.textContent = r.count; b.hidden = !r.count;
    } catch (e) { /* 센터 개수는 없어도 된다 */ }
  }

  // ---------- 시작 ----------
  (async function start() {
    let list = [];
    try { list = await loadJobs(); } catch (e) { showEmpty(`job 목록을 읽지 못함: ${e.message}`); }
    const want = fromHash();
    const first = want && (want === OVERVIEW || list.some((j) => j.id === want)) ? want
      : (list.length ? list[0].id : OVERVIEW);
    await choose(first, false);
    connect();
    needs();
  })();
})();
