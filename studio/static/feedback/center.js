/* 피드백 센터 화면 (#132): GET /feedback·/feedback/stats·/feedback/groups를 읽어 그리고, SSE로 다시 읽는다.
   ?job=<id>로 열면 그 job만, ?tab=mine이면 '내 결정 필요'. 대화·버튼은 thread.js(FbThread)가 그린다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const q = new URLSearchParams(location.search);
  let tab = q.get("tab") === "mine" ? "mine" : q.get("tab") === "rules" ? "rules" : "all";
  let items = [], picked = new Set(), stageLabels = {};

  function toast(msg, bad) {
    const t = $("toast");
    t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => { t.className = "toast"; }, bad ? 5000 : 2400);
  }
  async function get(url) {
    const r = await fetch(url);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
    return j;
  }
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : `HTTP ${r.status}`);
    return j;
  }
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
  const hrs = (x) => (x == null ? "–" : x < 1 ? `${Math.round(x * 60)}분` : `${x.toFixed(1)}시간`);

  function drawStats(s) {
    const o = s.overall;
    const rows = (obj, names) => Object.entries(obj).map(([k, v]) => `<tr><td>${esc(names[k] || k)}</td><td>${v.total}</td><td>${v.open}</td>` +
      `<td>${pct(v.applied_rate)}</td><td>${hrs(v.avg_hours)}</td></tr>`).join("");
    const head = "<tr><th></th><th>전체</th><th>진행</th><th>반영률</th><th>처리</th></tr>";
    $("stats").innerHTML = [["전체", o.total], ["진행 중", o.open], ["내 결정 필요", o.needs_me], ["반영률", pct(o.applied_rate)],
      ["평균 처리 시간", hrs(o.avg_hours)], ["닫힘", o.closed], ["보류", o.hold]]
      .map(([k, v]) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`).join("") +
      `<div class="stat wide">Claude 응답: ${Object.entries(s.stances).map(([k, v]) => `${esc(k)} ${v}`).join(" · ") || "없음"} · 규칙 후보 ${s.rules}` +
      `<details><summary>단계·출처별</summary><table>${head}${rows(s.by_stage, stageLabels)}</table><table>${head}${rows(s.by_source, FbThread.SRC)}</table></details></div>`;
  }

  function filters() {
    const p = new URLSearchParams();
    if (tab === "mine") p.set("needs_me", "true");
    for (const [id, key] of [["fStatus", "status"], ["fStage", "stage"], ["fJob", "job"], ["fSource", "source"], ["fAuthor", "author"]]) {
      if ($(id).value) p.set(key, $(id).value);
    }
    return p.toString();
  }

  function drawList() {
    $("filters").hidden = tab === "rules";
    if (!items.length) { $("list").innerHTML = `<p class="empty">${tab === "mine" ? "지금 내가 결정할 피드백이 없음" : "피드백 없음"}</p>`; return; }
    $("list").innerHTML = items.map((f) => `<div class="pick">${f.author === "user" ? `<input type="checkbox" data-pick="${esc(f.job_id)}|${esc(f.id)}"` +
      `${picked.has(`${f.job_id}|${f.id}`) ? " checked" : ""} title="묶음에 넣기">` : "<span></span>"}${FbThread.box(f, { showJob: true })}</div>`).join("");
  }

  async function drawRules() {
    $("filters").hidden = true;
    const r = await get("/feedback/groups");
    $("list").innerHTML = r.items.length ? r.items.slice().reverse().map((g) => `<div class="box"><div class="box-h"><b>${esc(g.title)}</b>` +
      `<span class="small muted">${esc(g.status)} · ${esc(g.by)} · ${esc((g.created_at || "").replace("T", " ").slice(0, 16))}</span></div>` +
      `<p class="fb-text">${esc(g.text)}</p><div class="small muted">들어갈 곳 ${esc(g.target || "–")} · 근거 ${g.refs.map((x) => `<code>${esc(x.job_id)}/${esc(x.fb_id)}</code>`).join(" ")}</div>` +
      (g.why ? `<div class="small muted">${esc(g.why)}</div>` : "") + "</div>").join("")
      : `<p class="empty">규칙 후보 없음 — 전체 탭에서 비슷한 피드백을 골라 묶으세요</p>`;
  }

  async function load() {
    try {
      const [st, mine] = await Promise.all([get("/feedback/stats"), get("/feedback?needs_me=true&author=user")]);
      drawStats(st);
      $("mineCnt").textContent = mine.count;
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === tab));
      if (tab === "rules") return drawRules();
      items = (await get(`/feedback?${filters()}`)).items;
      drawList();
    } catch (e) { toast(e.message, true); }
  }

  async function initFilters() {
    const [all, jobs, ov] = await Promise.all([get("/feedback?author="), get("/jobs"), get("/flow/overview?limit=100").catch(() => ({ nodes: [] }))]);
    ov.nodes.forEach((n) => { stageLabels[n.id] = n.label; });
    const opt = (sel, list) => { sel.innerHTML += list.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join(""); };
    opt($("fStatus"), all.statuses.map((s) => [s, s]));
    opt($("fSource"), all.sources.map((s) => [s, FbThread.SRC[s] || s]));
    opt($("fStage"), ov.nodes.map((n) => [n.id, n.label]));
    opt($("fJob"), jobs.map((j) => [j.id, j.id]));
    if (q.get("job")) $("fJob").value = q.get("job");
  }

  function pickInfo() {
    $("selInfo").textContent = picked.size ? `${picked.size}개 고름` : "";
    $("groupBtn").disabled = picked.size < 2;
    $("groupCnt").textContent = picked.size;
  }
  async function group(useClaude) {
    const body = { items: [...picked].map((k) => ({ job_id: k.split("|")[0], fb_id: k.split("|")[1] })), use_claude: useClaude,
      text: $("gText").value.trim(), title: $("gTitle").value.trim(), target: $("gTarget").value.trim() };
    try {
      const rc = await post("/feedback/groups", body);
      toast(`규칙 후보 ${rc.id} → neon 전달`);
      picked.clear(); pickInfo(); $("group").hidden = true; tab = "rules"; load();
    } catch (e) { toast(e.message, true); }
  }

  document.querySelector(".tabs").addEventListener("click", (ev) => {
    const t = ev.target.closest(".tab");
    if (t) { tab = t.dataset.tab; load(); }
  });
  $("filters").addEventListener("change", (ev) => { if (ev.target.tagName === "SELECT") load(); });
  $("list").addEventListener("change", (ev) => {
    const k = ev.target.dataset.pick;
    if (!k) return;
    if (ev.target.checked) picked.add(k); else picked.delete(k);
    pickInfo();
  });
  $("groupBtn").onclick = () => { $("group").hidden = false; };
  $("gCancel").onclick = () => { $("group").hidden = true; };
  $("gManual").onclick = () => group(false);
  $("gClaude").onclick = () => group(true);
  FbThread.bind($("list"), { refresh: load, toast });

  function live() {
    const es = new EventSource("/events"), dot = $("live");
    es.onopen = () => { dot.className = "live on"; dot.lastChild.textContent = "실시간"; };
    es.onerror = () => { dot.className = "live off"; dot.lastChild.textContent = "다시 연결 중"; };
    let t = null;
    const later = () => {
      if (document.activeElement && /TEXTAREA|INPUT/.test(document.activeElement.tagName) && document.activeElement.value) return;
      clearTimeout(t); t = setTimeout(load, 250);
    };
    ["feedback", "note", "wizard", "timeline", "supervisor"].forEach((type) => es.addEventListener(type, later));
  }

  (async () => {
    try { await initFilters(); } catch (e) { toast(e.message, true); }
    await load();
    live();
  })();
})();
