/* 제작 흐름 대시보드 본체 (#126): job 고르기·전체 보기, 데이터 읽기, SSE 실시간 갱신. 첨부·피드백·서랍(#128)은 notes.js, 감독(#129)은 supervisor.js. */
(function () {
  "use strict";
  const G = window.Graph, Panel = window.Panel, Notes = window.Notes, Sup = window.Supervisor;
  const $ = (id) => document.getElementById(id);
  const OVERVIEW = "__overview__";
  const PANEL_W = 400;
  const SSE_TYPES = ["job", "element", "timeline", "wizard", "capture", "selection", "inbox", "note", "supervisor", "feedback"];

  const state = { mode: "job", jobId: null, data: null, jobs: [], selected: null, fitted: false, tab: "detail", sup: { rsi: null, reviews: [] } };
  const canvas = $("canvas"), world = $("world"), nodesEl = $("nodes"), svg = $("edges"), layer = $("edgeLayer");
  const panel = $("panel"), picker = $("picker"), empty = $("empty");
  const view = G.viewport(canvas, world);
  view.apply();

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

  function draw() {
    const d = state.data;
    if (!d) { nodesEl.innerHTML = ""; layer.innerHTML = ""; showEmpty("job이 없습니다. 위자드에서 job을 만들면 여기에 흐름이 나타납니다."); return; }
    showEmpty(state.mode === "overview" && !d.total ? "최근 job이 없습니다." : "");
    G.render(nodesEl, d, { mode: state.mode, selected: state.selected, badge: (n) => Sup.badge(n, state.mode) });
    G.drawEdges(svg, layer, nodesEl, d, { mode: state.mode });
    Sup.drawNode(nodesEl, layer, state.sup);
    if (!state.fitted) { fit(); state.fitted = true; }
    if (state.selected) openPanel(state.selected, false);
  }

  function fit() { view.fit(nodesEl, panel.classList.contains("open") ? PANEL_W : 0); }

  const labels = () => Object.fromEntries(((state.data && state.data.nodes) || []).map((n) => [n.id, n.label]));
  function openSupervisor(user) {
    state.selected = Sup.ID;
    nodesEl.querySelectorAll(".node").forEach((el) => el.classList.toggle("sel", el.dataset.id === Sup.ID));
    $("panelTabs").hidden = true;
    const scroll = $("panelBody").scrollTop;
    Panel.keepInputs($("panelBody"), () => Sup.panel($("panelHead"), $("panelBody"), { sup: state.sup, labels: labels() }));
    if (!user) $("panelBody").scrollTop = scroll;
    panel.classList.add("open");
    if (user) Sup.loadExtra().then(() => { if (state.selected === Sup.ID) openSupervisor(false); });
  }

  function openPanel(id, user) {
    if (id === Sup.ID) return openSupervisor(user);
    const node = state.data && state.data.nodes.find((n) => n.id === id);
    if (!node) return;
    state.selected = id;
    nodesEl.querySelectorAll(".node").forEach((el) => el.classList.toggle("sel", el.dataset.id === id));
    const scroll = $("panelBody").scrollTop;
    Panel.show(panel, $("panelHead"), $("panelBody"), node,
      { mode: state.mode, jobId: state.jobId, jobs: (state.data.jobs || []), tab: state.tab, sup: state.sup }, $("panelTabs"));
    if (!user) $("panelBody").scrollTop = scroll;
    Notes.redrawDrawer();
  }

  function closePanel() {
    state.selected = null;
    Panel.hide(panel);
    nodesEl.querySelectorAll(".node.sel").forEach((el) => el.classList.remove("sel"));
    Notes.redrawDrawer();
  }

  async function choose(value, push) {
    if (value === OVERVIEW) { state.mode = "overview"; state.jobId = null; }
    else { state.mode = "job"; state.jobId = value; }
    picker.value = value || OVERVIEW;
    if (push) history.replaceState(null, "", value === OVERVIEW ? "#overview" : `#job=${encodeURIComponent(value)}`);
    state.fitted = false;
    closePanel();
    await refresh();
  }

  // ---------- 이벤트 ----------
  nodesEl.addEventListener("click", (ev) => {
    const el = ev.target.closest(".node");
    if (el) openPanel(el.dataset.id, true);
  });
  panel.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-close]")) closePanel();
    const link = ev.target.closest("[data-job]");
    if (link) choose(link.dataset.job, true);
  });
  $("panelTabs").addEventListener("click", (ev) => {
    const t = ev.target.closest("[data-tab]");
    if (t && state.selected) { state.tab = t.dataset.tab; openPanel(state.selected, true); $("panelBody").scrollTop = 0; }
  });
  // 노드 카드에 파일을 끌어 놓으면 그 노드에 첨부 (job 화면)
  nodesEl.addEventListener("dragover", (ev) => {
    const el = ev.target.closest(".node");
    if (!el || el.dataset.id === Sup.ID || state.mode !== "job" || ![...ev.dataTransfer.types].includes("Files")) return;
    ev.preventDefault();
    nodesEl.querySelectorAll(".node.dropping").forEach((n) => n !== el && n.classList.remove("dropping"));
    el.classList.add("dropping");
  });
  nodesEl.addEventListener("dragleave", (ev) => { const el = ev.target.closest(".node"); if (el && !el.contains(ev.relatedTarget)) el.classList.remove("dropping"); });
  nodesEl.addEventListener("drop", (ev) => {
    const el = ev.target.closest(".node");
    if (!el || el.dataset.id === Sup.ID || state.mode !== "job" || !ev.dataTransfer.files.length) return;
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
  $("fit").addEventListener("click", fit);
  $("zoomIn").addEventListener("click", () => view.zoomBy(1.2));
  $("zoomOut").addEventListener("click", () => view.zoomBy(1 / 1.2));
  $("reload").addEventListener("click", async () => { await loadJobs(); await refresh(); });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { if (Notes.drawerOpen()) Notes.openDrawer(false); else closePanel(); }
    if (ev.key === "f" && ev.target === document.body) fit();
  });
  window.addEventListener("resize", () => { if (state.data) fit(); });
  window.addEventListener("hashchange", () => {
    const want = fromHash();
    if (want && want !== (state.mode === "overview" ? OVERVIEW : state.jobId)) choose(want, false);
  });

  Notes.init({
    ctx: () => {
      const job = state.mode === "job" && state.jobId, node = job && state.data && state.data.nodes.find((n) => n.id === state.selected);
      return { jobId: job || null, stage: node ? node.id : null, label: node ? node.label : "" };
    },
    refresh: () => refresh(),
  });
  Sup.init({
    ctx: () => ({ ...Notes.ctxNow(), selected: state.selected }),
    refresh: () => refresh(), toast: Notes.toast, redraw: () => state.selected && openPanel(state.selected, false),
  });

  $("legend").innerHTML = ["대기", "진행", "완료", "오류", "준비 중"].map(G.pill).join("");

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
