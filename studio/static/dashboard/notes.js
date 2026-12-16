/* 노드별 첨부·피드백 탭과 참고 자료 서랍 (#128). 전역 Notes. 의존: Graph. 빌드·CDN 없음.
   Notes.init({ ctx, refresh }) — ctx() → { jobId, stage, label } (job 화면에서 노드가 열려 있을 때만 stage). */
(function () {
  "use strict";
  const { esc, fmtTime } = window.Graph;
  const $ = (id) => document.getElementById(id);
  const enc = encodeURIComponent;
  const STATUSES = ["열림", "반영함", "보류"];
  const SVG = (d, s = 13) => `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const IC = {
    clip: SVG('<path d="M21 12.5l-8.5 8.5a5 5 0 0 1-7-7L14 5.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4L15.5 8.6"/>'),
    chat: SVG('<path d="M4 5h16v11H9l-5 4z"/>'),
    link: SVG('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>'),
    doc: SVG('<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5"/>', 22),
    up: SVG('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>', 20),
    lib: SVG('<path d="M4 4h16v6H4zM4 14h16v6H4zM10 7h4M10 17h4"/>'),
  };
  const size = (b) => (b == null ? "" : b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`);
  let opts = { ctx: () => ({}), refresh: () => {} };
  let lib = { items: [], tags: {}, tag: "", q: "" };

  // ---------- HTTP ----------
  async function handle(r) {
    let j = null;
    try { j = await r.json(); } catch (e) { /* 본문 없음 */ }
    if (!r.ok) throw new Error(j && j.detail ? (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)) : `HTTP ${r.status}`);
    return j;
  }
  const send = (method, url, body) => fetch(url, { method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined }).then(handle);
  function upload(url, files, tags, memo) {
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    fd.append("tags", tags || ""); fd.append("memo", memo || "");
    return fetch(url, { method: "POST", body: fd }).then(handle);
  }
  let toastTimer = null;
  function toast(msg, bad) {
    const t = $("toast");
    t.textContent = msg; t.className = `toast show${bad ? " bad" : ""}`;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = "toast"; }, bad ? 5000 : 2200);
  }
  async function act(fn, ok) {
    try { const out = await fn(); if (ok) toast(ok); await opts.refresh(); return out; }
    catch (e) { toast(e.message, true); return null; }
  }

  // ---------- 미리보기 ----------
  const safeHref = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "#");
  function preview(a, fileUrl) {
    if (a.kind === "url" || a.library_kind === "url") {
      return `<a class="att-url" href="${safeHref(a.url)}" target="_blank" rel="noopener noreferrer">${IC.link}${esc(a.url)}</a>`;
    }
    if (a.missing) return `<p class="reason small">서랍에서 지워진 자료</p>`;
    const m = a.mime || "";
    if (m.startsWith("image/")) return `<a href="${fileUrl}" target="_blank" rel="noopener"><img class="att-img" loading="lazy" src="${fileUrl}" alt="${esc(a.name)}"></a>`;
    if (m.startsWith("audio/")) return `<audio class="att-media" controls preload="none" src="${fileUrl}"></audio>`;
    if (m.startsWith("video/")) return `<video class="att-media" controls preload="metadata" playsinline src="${fileUrl}"></video>`;
    if (m.startsWith("text/")) return `<button class="mini" data-act="peek" data-url="${fileUrl}">미리보기</button><pre class="json peek" hidden></pre>`;
    return `<a class="mini" href="${fileUrl}" target="_blank" rel="noopener">${IC.doc}열기</a>`;
  }
  const tagsHtml = (tags) => (tags || []).map((t) => `<span class="ntag">#${esc(t)}</span>`).join("");
  const editBox = (kind, id, tags, memo) => `<details class="edit"><summary>편집</summary>
    <input class="in" data-f="tags" value="${esc((tags || []).join(", "))}" placeholder="태그 (쉼표로)">
    <textarea class="in" data-f="memo" rows="2" placeholder="메모">${esc(memo || "")}</textarea>
    <button class="mini pri" data-act="${kind}" data-id="${esc(id)}">저장</button></details>`;
  const dropzone = (act, hint) => `<div class="drop" data-drop="${act}" tabindex="0">${IC.up}<div><b>파일을 끌어 놓거나 클릭</b>
    <div class="small muted">${esc(hint)}</div></div><input type="file" multiple hidden data-pick="${act}"></div>`;
  const HINT = "png·jpg·webp·gif 10MB · pdf·txt·md 20MB · mp3·wav·m4a 50MB · mp4·mov 300MB · 한 번에 20개";

  // ---------- 첨부 탭 ----------
  function attachTab(node, ctx) {
    const list = (node.notes && node.notes.attachments) || [];
    const base = `/jobs/${enc(ctx.jobId)}/notes/attachments/`;
    const items = list.slice().reverse().map((a) => {
      const fileUrl = `${base}${enc(a.id)}/file`;
      const from = a.kind === "library" ? `<span class="ntag lib">${IC.lib}서랍</span>` : "";
      const libMeta = a.kind === "library" ? tagsHtml(a.library_tags) + (a.library_memo ? `<div class="small muted">${esc(a.library_memo)}</div>` : "") : "";
      return `<div class="box att"><div class="box-h"><span class="att-name" title="${esc(a.name)}">${esc(a.name || a.url || "")}</span>
        <span class="small muted">${esc(size(a.bytes))}</span></div>${preview(a, fileUrl)}
        <div class="row">${from}${tagsHtml(a.tags)}${libMeta}</div>${a.memo ? `<p class="memo">${esc(a.memo)}</p>` : ""}
        <div class="row small muted"><span>${esc(fmtTime(a.added_at))}</span>
        ${a.path && !a.missing ? `<a class="mini" href="${fileUrl}?download=1">내려받기</a>` : ""}
        ${editBox("att-save", a.id, a.tags, a.memo)}<button class="mini danger" data-act="att-del" data-id="${esc(a.id)}">${a.kind === "library" ? "연결 끊기" : "삭제"}</button></div></div>`;
    }).join("");
    const err = node.notes && node.notes.error ? `<p class="reason">${esc(node.notes.error)}</p>` : "";
    return `${err}<div class="sec"><h4>이 단계에 파일 첨부</h4>${dropzone("att", HINT)}
      <div class="row"><input class="in grow" data-keep="att-tags" placeholder="태그 (쉼표로)"><input class="in grow" data-keep="att-memo" placeholder="메모"></div></div>
      <div class="sec"><h4>URL 첨부</h4><div class="row"><input class="in grow" data-keep="url" placeholder="https://…">
      <input class="in" style="width:110px" data-keep="url-name" placeholder="이름(선택)"><button class="mini pri" data-act="url-add">추가</button></div>
      <p class="small muted">주소만 저장하고 가져오지 않습니다. 서랍 자료는 위 '참고 자료 서랍'에서 연결하세요.</p></div>
      <div class="sec"><h4>첨부 ${list.length}개</h4>${items || `<p class="muted">아직 없음</p>`}</div>`;
  }

  // ---------- 피드백 탭 ----------
  function feedbackTab(node) {
    const list = (node.notes && node.notes.feedback) || [];
    const order = { "열림": 0, "보류": 1, "반영함": 2 };
    const items = list.slice().sort((a, b) => (order[a.status] - order[b.status]) || (b.created_at || "").localeCompare(a.created_at || ""))
      .map((f) => `<div class="box fb fb-${esc(f.status)}"><div class="box-h"><span>${f.author === "supervisor"
        ? `<span class="tag t-rb">감독${f.verdict ? " · " + esc(f.verdict) : ""}</span>` : `<span class="tag t-대기">메모</span>`}
        <span class="small muted">${esc(fmtTime(f.created_at))}</span></span>
        <select class="in fbsel" data-act="fb-status" data-id="${esc(f.id)}">${STATUSES.map((s) =>
          `<option${s === f.status ? " selected" : ""}>${s}</option>`).join("")}</select></div>
        <p class="fb-text">${esc(f.text)}</p>
        <div class="row"><input class="in grow" data-f="applied" value="${esc(f.applied_to || "")}" placeholder="반영한 곳 (패치·파일·링크)">
        <button class="mini" data-act="fb-applied" data-id="${esc(f.id)}">저장</button></div>
        ${f.history && f.history.length > 1 ? `<div class="small muted hist">${f.history.map((h) => `${esc(fmtTime(h.at))} ${esc(h.status)}`).join(" → ")}</div>` : ""}</div>`).join("");
    const open = list.filter((f) => f.status === "열림").length;
    return `<div class="sec"><h4>피드백 쓰기</h4><textarea class="in" rows="3" data-keep="fb-text" placeholder="이 단계에 대한 메모·수정 요청"></textarea>
      <div class="row" style="justify-content:flex-end"><button class="mini pri" data-act="fb-add">${IC.chat}추가</button></div></div>
      <div class="sec"><h4>피드백 ${list.length}개 · 열림 ${open}개</h4>${items || `<p class="muted">아직 없음</p>`}</div>`;
  }

  // ---------- 서랍 ----------
  async function loadLibrary() {
    try {
      const q = new URLSearchParams();
      if (lib.tag) q.set("tag", lib.tag);
      if (lib.q) q.set("q", lib.q);
      const d = await fetch(`/library?${q}`, { cache: "no-store" }).then(handle);
      lib.items = d.items; lib.tags = d.tags;
    } catch (e) { toast(e.message, true); }
    drawDrawer();
  }
  function drawDrawer() {
    const c = opts.ctx(), target = c.jobId && c.stage;
    $("drawerTarget").textContent = target ? `연결 대상: ${c.label} · ${c.jobId}` : "job 화면에서 노드를 열면 '이 단계에 연결'을 쓸 수 있습니다";
    const tags = Object.keys(lib.tags).sort().map((t) => `<button class="ntag pick${t === lib.tag ? " on" : ""}" data-act="lib-tag" data-tag="${esc(t)}">#${esc(t)} ${lib.tags[t]}</button>`).join("");
    const items = lib.items.map((i) => {
      const url = `/library/${enc(i.id)}/file`;
      const thumb = i.kind === "url" ? `<div class="thumb">${IC.link}</div>`
        : (i.mime || "").startsWith("image/") ? `<img class="thumb" loading="lazy" src="${url}" alt="">` : `<div class="thumb">${IC.doc}</div>`;
      return `<div class="box lib-item">${thumb}<div class="grow min0"><div class="att-name" title="${esc(i.name)}">${esc(i.name)}</div>
        ${i.kind === "url" ? `<a class="small att-url" href="${safeHref(i.url)}" target="_blank" rel="noopener noreferrer">${esc(i.url)}</a>`
          : `<div class="small muted">${esc(size(i.bytes))} · <a href="${url}" target="_blank" rel="noopener">열기</a></div>`}
        <div class="row">${tagsHtml(i.tags)}</div>${i.memo ? `<p class="memo">${esc(i.memo)}</p>` : ""}
        <div class="row"><button class="mini pri" data-act="lib-link" data-id="${esc(i.id)}"${target ? "" : " disabled"}>${IC.link}이 단계에 연결</button>
        ${editBox("lib-save", i.id, i.tags, i.memo)}<button class="mini danger" data-act="lib-del" data-id="${esc(i.id)}">삭제</button></div></div></div>`;
    }).join("");
    const keep = ["libTags", "libMemo", "libUrl"].map((k) => [k, $(k) ? $(k).value : ""]);
    $("drawerBody").innerHTML = `<div class="sec"><h4>서랍에 올리기</h4>${dropzone("lib", HINT)}
      <div class="row"><input class="in grow" id="libTags" placeholder="태그 (쉼표로)"><input class="in grow" id="libMemo" placeholder="메모"></div>
      <div class="row"><input class="in grow" id="libUrl" placeholder="https://… (URL 자료)"><button class="mini pri" data-act="lib-url">URL 추가</button></div></div>
      <div class="sec"><h4>찾기</h4><input class="in" id="libQ" value="${esc(lib.q)}" placeholder="이름·메모·태그">
      <div class="row" style="margin-top:6px">${tags || `<span class="small muted">태그 없음</span>`}</div></div>
      <div class="sec"><h4>자료 ${lib.items.length}개</h4>${items || `<p class="muted">아직 없음</p>`}</div>`;
    keep.forEach(([k, v]) => { $(k).value = v; });
  }
  function openDrawer(on) {
    const d = $("drawer"), show = on == null ? !d.classList.contains("open") : on;
    d.classList.toggle("open", show);
    $("drawerBtn").classList.toggle("on", show);
    if (show) loadLibrary();
  }

  // ---------- 동작 ----------
  const val = (root, key) => { const el = root.querySelector(`[data-keep="${key}"]`); return el ? el.value.trim() : ""; };
  const clear = (root, ...keys) => keys.forEach((k) => { const el = root.querySelector(`[data-keep="${k}"]`); if (el) el.value = ""; });
  function uploadTo(where, files, root) {
    files = [...files];
    if (!files.length) return;
    if (files.length > 20) return toast("한 번에 20개까지", true);
    const c = opts.ctx();
    toast(`올리는 중… ${files.length}개`);
    if (where === "lib") {
      return act(() => upload("/library/files", files, $("libTags").value, $("libMemo").value), "서랍에 저장")
        .then((out) => { if (out) { $("libMemo").value = ""; loadLibrary(); } });
    }
    if (!c.jobId || !c.stage) return toast("job 화면에서 노드를 먼저 여세요", true);
    return act(() => upload(`/jobs/${enc(c.jobId)}/notes/${enc(c.stage)}/files`, files, val(root, "att-tags"), val(root, "att-memo")),
      `${c.label}에 첨부`).then((out) => out && clear(root, "att-memo"));
  }
  async function onClick(ev, root) {
    const b = ev.target.closest("[data-act], [data-drop]");
    if (!b || b.disabled) return;
    if (b.dataset.drop) { if (!ev.target.closest("input")) b.querySelector("input[type=file]").click(); return; }
    const c = opts.ctx(), id = b.dataset.id, box = b.closest(".box"), jobBase = `/jobs/${enc(c.jobId)}/notes`;
    const field = (f) => { const el = box && box.querySelector(`[data-f="${f}"]`); return el ? el.value : undefined; };
    switch (b.dataset.act) {
      case "peek": {
        const pre = b.nextElementSibling;
        if (pre.hidden) pre.textContent = (await fetch(b.dataset.url).then((r) => r.text())).slice(0, 4000);
        pre.hidden = !pre.hidden; break;
      }
      case "url-add":
        if (await act(() => send("POST", `${jobBase}/${enc(c.stage)}/urls`, { url: val(root, "url"), name: val(root, "url-name") || null,
          tags: val(root, "att-tags") ? val(root, "att-tags").split(/[,\s]+/) : null }), "URL 첨부")) clear(root, "url", "url-name");
        break;
      case "att-save": await act(() => send("PUT", `${jobBase}/attachments/${enc(id)}`, { tags: field("tags").split(/[,\s]+/).filter(Boolean), memo: field("memo") }), "저장"); break;
      case "att-del": if (confirm("이 첨부를 지울까요?")) await act(() => send("DELETE", `${jobBase}/attachments/${enc(id)}`), "지움"); break;
      case "fb-add":
        if (await act(() => send("POST", `${jobBase}/${enc(c.stage)}/feedback`, { text: val(root, "fb-text") }), "피드백 추가")) clear(root, "fb-text");
        break;
      case "fb-applied": await act(() => send("PUT", `${jobBase}/feedback/${enc(id)}`, { applied_to: field("applied") }), "저장"); break;
      case "lib-tag": lib.tag = lib.tag === b.dataset.tag ? "" : b.dataset.tag; loadLibrary(); break;
      case "lib-url":
        if (await act(() => send("POST", "/library/urls", { url: $("libUrl").value.trim(), tags: $("libTags").value.split(/[,\s]+/).filter(Boolean),
          memo: $("libMemo").value }), "서랍에 URL 저장")) { $("libUrl").value = ""; loadLibrary(); }
        break;
      case "lib-save": if (await act(() => send("PUT", `/library/${enc(id)}`, { tags: field("tags").split(/[,\s]+/).filter(Boolean), memo: field("memo") }), "저장")) loadLibrary(); break;
      case "lib-del": if (confirm("서랍에서 지울까요? (연결된 job이 있으면 지워지지 않습니다)") && await act(() => send("DELETE", `/library/${enc(id)}`), "지움")) loadLibrary(); break;
      case "lib-link":
        if (!c.jobId || !c.stage) return toast("job 화면에서 노드를 먼저 여세요", true);
        await act(() => send("POST", `${jobBase}/${enc(c.stage)}/library-links`, { library_id: id }), `${c.label}에 연결`);
        break;
      case "drawer-close": openDrawer(false); break;
      default:
    }
  }
  function wire(root) {
    root.addEventListener("click", (ev) => onClick(ev, root));
    root.addEventListener("change", (ev) => {
      const t = ev.target;
      if (t.dataset.pick) { uploadTo(t.dataset.pick, t.files, root); t.value = ""; }
      if (t.dataset.act === "fb-status") act(() => send("PUT", `/jobs/${enc(opts.ctx().jobId)}/notes/feedback/${enc(t.dataset.id)}`, { status: t.value }), `상태: ${t.value}`);
    });
    root.addEventListener("dragover", (ev) => {
      if (![...ev.dataTransfer.types].includes("Files")) return;
      ev.preventDefault();
      const z = ev.target.closest("[data-drop]") || root.querySelector("[data-drop]");
      if (z) z.classList.add("over");
    });
    root.addEventListener("dragleave", (ev) => { const z = ev.target.closest("[data-drop]"); if (z) z.classList.remove("over"); });
    root.addEventListener("drop", (ev) => {
      if (!ev.dataTransfer.files.length) return;
      ev.preventDefault();
      root.querySelectorAll(".drop.over").forEach((z) => z.classList.remove("over"));
      const z = ev.target.closest("[data-drop]");
      uploadTo(z ? z.dataset.drop : root.dataset.dropDefault, ev.dataTransfer.files, root);
    });
  }

  function init(o) {
    opts = o;
    const panel = $("panel"), drawer = $("drawer");
    panel.dataset.dropDefault = "att"; drawer.dataset.dropDefault = "lib";
    wire(panel); wire(drawer);
    $("drawerBtn").addEventListener("click", () => openDrawer());
    let qt = null;
    drawer.addEventListener("input", (ev) => {
      if (ev.target.id !== "libQ") return;
      clearTimeout(qt); qt = setTimeout(() => { lib.q = ev.target.value.trim(); loadLibrary().then(() => { const q = $("libQ"); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }); }, 300);
    });
  }

  const drawerOpen = () => $("drawer").classList.contains("open");
  window.Notes = { init, toast, ctxNow: () => opts.ctx(), uploadToNode: (files) => uploadTo("att", files, $("panel")), attachTab, feedbackTab, IC, openDrawer, drawerOpen, reloadLibrary: () => drawerOpen() && loadLibrary(), redrawDrawer: () => drawerOpen() && drawDrawer() };
})();
