/* 보이스 라이브러리 (T-22, #140): 드래그앤드롭 등록, SSE 진행, 프로필 카드(참조 듣기·미리듣기·삭제). 의존성 없음. */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ROLE = { main: "메인(A)", narration: "해설(B)" };
  const PHASES = ["업로드", "분리", "받아쓰기", "문장 맞추기", "등록 완료"];
  let voices = [], uploading = false, registering = false, nameTouched = false, curName = "";
  const pending = {}; // 미리듣기 진행 중인 보이스 id

  function toast(msg, bad) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = "toast"), bad ? 6000 : 2800);
  }
  async function api(method, url, body) {
    const opt = { method, headers: { Accept: "application/json" } };
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    let data = null; try { data = await r.json(); } catch (e) { /* 본문 없음 */ }
    if (!r.ok) { const d = data && data.detail; throw Object.assign(new Error(typeof d === "string" ? d : JSON.stringify(d || r.statusText)), { status: r.status }); }
    return data;
  }

  // ---------- 진행 막대 ----------
  function showProg(title, phase, percent, msg, cls) {
    const p = $("prog"); p.hidden = false; p.className = "prog" + (cls ? " " + cls : "");
    $("progTitle").textContent = title; $("progMsg").textContent = msg || "";
    $("progBar").style.width = Math.max(0, Math.min(100, percent)) + "%";
    const at = PHASES.indexOf(phase);
    document.querySelectorAll("#phases li").forEach((li) => {
      const i = PHASES.indexOf(li.dataset.p);
      li.className = cls === "ok" || (at >= 0 && i < at) ? "done" : i === at ? "on" : "";
    });
  }
  const busy = () => { $("drop").classList.toggle("busy", uploading || registering); };

  // ---------- 목록 ----------
  async function load() {
    const d = await api("GET", "/voices");
    voices = d.voices; render();
    const run = d.tasks && d.tasks.running && d.tasks.running.register;
    if (run && !registering) { registering = true; busy(); showProg(`등록 중: ${run}`, "분리", 10, "진행 중인 등록에 다시 연결됨"); }
  }
  function render() {
    $("count").textContent = voices.length ? `${voices.length}개` : "";
    const el = $("list");
    if (!voices.length) { el.innerHTML = '<div class="empty">아직 등록된 보이스가 없습니다. 위에 MP4를 끌어다 놓아 보세요.</div>'; return; }
    el.innerHTML = voices.map((v) => {
      const s = v.source || {}, uses = (v.used_by || []).map((u) => `<span class="pill use">${esc(u.display_name || u.channel)} 기본 ${u.slot === "main" ? "메인" : "해설"}</span>`).join("");
      return `<article class="card" data-id="${esc(v.id)}">
        <div class="card-h"><b>${esc(v.name)}</b><span class="pill">${esc(ROLE[v.role] || v.role)}</span><span class="pill">${esc(v.engine || "엔진 기본")}</span>
          <span class="pill">참조 ${v.ref_duration_sec == null ? "?" : Number(v.ref_duration_sec).toFixed(1)}초</span>${uses}<span class="muted small">${esc(v.id)}</span></div>
        <p class="reftext">“${esc(v.ref_text || "")}”</p>
        <div class="meta">출처 ${esc(s.name || "?")}${s.duration_sec ? ` (${Number(s.duration_sec).toFixed(1)}초)` : ""} · 분리 ${esc(s.separation || "없음")} · 대본 ${esc(s.ref_text_source || "?")}${s.aligned ? " · 문장 경계 맞춤" : ""} · 등록 ${esc((v.created_at || "").replace("T", " ").slice(0, 16))}</div>
        <div class="row"><button class="mini" data-act="ref">▶ 참조 음성 듣기</button><audio data-role="refAudio" controls preload="none" hidden></audio></div>
        <div class="row"><input class="in" data-role="text" maxlength="120" placeholder="미리듣기 문장(120자까지)" value="안녕하세요, 이 목소리로 읽어 본 짧은 시험 문장입니다."><button class="mini pri" data-act="preview">미리듣기</button>
          <button class="mini danger" data-act="delete">삭제</button></div>
        <audio data-role="pvAudio" controls preload="none" hidden></audio><div class="err" data-role="err" hidden></div></article>`;
    }).join("");
  }
  const card = (id) => document.querySelector(`.card[data-id="${CSS.escape(id)}"]`);
  const setErr = (id, msg) => { const c = card(id); if (!c) return; const e = c.querySelector('[data-role="err"]'); e.textContent = msg || ""; e.hidden = !msg; };

  $("list").addEventListener("click", async (ev) => {
    const b = ev.target.closest("button[data-act]"); if (!b) return;
    const c = b.closest(".card"), id = c.dataset.id, v = voices.find((x) => x.id === id);
    if (b.dataset.act === "ref") { const a = c.querySelector('[data-role="refAudio"]'); a.src = `/voices/${encodeURIComponent(id)}/ref`; a.hidden = false; a.play().catch(() => {}); }
    else if (b.dataset.act === "preview") {
      setErr(id, ""); const text = c.querySelector('[data-role="text"]').value.trim();
      if (!text) return setErr(id, "미리듣기 문장을 입력해 주세요.");
      b.disabled = true; pending[id] = true;
      try { await api("POST", `/voices/${encodeURIComponent(id)}/preview`, { text }); b.textContent = "합성 중…"; }
      catch (e) { delete pending[id]; b.disabled = false; setErr(id, e.message); }
    } else if (b.dataset.act === "delete") {
      const used = (v.used_by || []).length;
      if (used) return setErr(id, "채널 기본 보이스로 쓰는 중이라 지울 수 없습니다. 채널 설정을 먼저 바꿔 주세요.");
      if (!confirm(`'${v.name}' 보이스를 삭제할까요?\n참조 음성과 프로필이 지워지고 되돌릴 수 없습니다.`)) return;
      try { await api("DELETE", `/voices/${encodeURIComponent(id)}`); toast("삭제했습니다"); await load(); } catch (e) { setErr(id, e.message); }
    }
  });

  // ---------- 등록(드래그앤드롭) ----------
  const stem = (n) => n.replace(/\.[^.]+$/, "").slice(0, 40);
  $("name").addEventListener("input", () => { nameTouched = true; });
  function upload(file) {
    if (uploading || registering) return toast("이미 등록 중입니다. 끝난 뒤 다시 해 주세요.", true);
    if (!/\.(mp4|mov|wav|mp3)$/i.test(file.name)) return toast("mp4·mov·wav·mp3 파일만 올릴 수 있습니다.", true);
    if (!nameTouched || !$("name").value.trim()) { $("name").value = stem(file.name); nameTouched = false; }
    const fd = new FormData();
    fd.append("file", file); fd.append("name", $("name").value.trim()); fd.append("role", $("role").value);
    fd.append("engine", $("engine").value); fd.append("ref_text", $("refText").value.trim());
    uploading = true; busy(); showProg(`올리는 중: ${file.name}`, "업로드", 0, "");
    const x = new XMLHttpRequest(); x.open("POST", "/voices"); x.setRequestHeader("Accept", "application/json");
    x.upload.onprogress = (e) => { if (e.lengthComputable) showProg(`올리는 중: ${file.name}`, "업로드", (e.loaded / e.total) * 8, `${(e.loaded / 1048576).toFixed(1)} / ${(e.total / 1048576).toFixed(1)}MB`); };
    x.onload = () => {
      uploading = false;
      let d = null; try { d = JSON.parse(x.responseText); } catch (e) { /* ignore */ }
      if (x.status === 202) { registering = true; curName = d.name; showProg(`등록 중: ${d.name}`, "분리", 10, "Demucs로 목소리 분리 중…"); }
      else { const det = d && d.detail; showProg("등록 실패", null, 0, "", "err"); $("progMsg").textContent = typeof det === "string" ? det : "업로드 실패 (" + x.status + ")"; toast($("progMsg").textContent, true); }
      busy();
    };
    x.onerror = () => { uploading = false; busy(); showProg("등록 실패", null, 0, "서버에 연결할 수 없음", "err"); };
    x.send(fd);
  }
  const drop = $("drop");
  drop.addEventListener("click", () => $("file").click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } });
  $("file").addEventListener("change", (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; });
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files; if (f && f[0]) upload(f[0]); });
  window.addEventListener("dragover", (e) => e.preventDefault()); window.addEventListener("drop", (e) => e.preventDefault());

  // ---------- SSE ----------
  function onVoice(e) {
    if (e.action === "deleted" || e.action === "registered") return load().catch(() => {});
    if (e.action !== "task") return;
    if (e.kind === "register") {
      if (e.phase === "progress" || e.phase === "start") showProg(`등록 중: ${curName || e.voice_id}`, e.step || "분리", e.percent || 10, e.message || "");
      else if (e.phase === "done") { registering = false; nameTouched = false; $("name").value = ""; $("refText").value = ""; showProg("등록 완료", "등록 완료", 100, e.message || "", "ok"); toast("보이스 등록 완료"); busy(); load(); }
      else if (e.phase === "error") { registering = false; showProg("등록 실패", e.step, e.percent || 0, e.message || "", "err"); toast(e.message || "등록 실패", true); busy(); }
    } else if (e.kind === "preview") {
      const id = e.voice_id, c = card(id); if (!c) return;
      const btn = c.querySelector('[data-act="preview"]');
      if (e.phase === "done") {
        delete pending[id]; btn.disabled = false; btn.textContent = "미리듣기";
        const a = c.querySelector('[data-role="pvAudio"]'); a.src = `/voices/${encodeURIComponent(id)}/preview.wav?t=${Date.now()}`; a.hidden = false; a.play().catch(() => {});
      } else if (e.phase === "error") { delete pending[id]; btn.disabled = false; btn.textContent = "미리듣기"; setErr(id, e.message); }
    }
  }
  function connect() {
    const es = new EventSource("/events?job_id=voices");
    es.onopen = () => { $("live").className = "live on"; $("live").lastElementChild.textContent = "실시간"; };
    es.onerror = () => { $("live").className = "live off"; $("live").lastElementChild.textContent = "재연결 중"; };
    es.addEventListener("voice", (m) => { try { onVoice(JSON.parse(m.data)); } catch (err) { /* 무시 */ } });
  }
  load().catch((e) => toast(e.message, true)); connect();
})();
