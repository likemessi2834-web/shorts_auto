/* 검토 화면 (#137): 9:16 프리뷰 + 승인/수정/거부 + Revoke + A/B 배너. 바닐라 JS, API는 api_review.py. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const enc = encodeURIComponent;
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const JOB = decodeURIComponent(location.pathname.split("/")[2] || "");
  const VARIANT = new URLSearchParams(location.search).get("variant");
  const Q = VARIANT ? `?variant=${enc(VARIANT)}` : "";
  const API = `/jobs/${enc(JOB)}/review`;

  // 표준 편집 용어 칩(docs/04 §1 예시 문장). 누르면 입력칸에 문장이 들어간다.
  const CHIPS = [["펀치인", "핵심 단어 순간 화면을 당김", "'다 똑같습니다' 순간 20% 펀치인 걸어줘"],
    ["줌아웃", "당긴 화면을 원복", "설명 끝나는 18초에 부드럽게 줌아웃해 줘"],
    ["점프 컷", "말 사이 공백 제거", "0.25초 이상 무음을 점프 컷으로 잘라줘"],
    ["패스트 컷", "빠른 장면 연타", "0~3초를 0.8초 패스트 컷 3개로 쪼개줘"],
    ["휴지 삽입", "반전 직전 말을 멈춤", "정답 직전에 0.4초 휴지 넣어줘"],
    ["속도 조절", "배속 미세 조정", "sc_04가 빨라. 1.05배속으로 늦춰줘"],
    ["키워드 팝업", "핵심 숫자를 중앙에 크게", "'4배 상승' 숫자만 중앙 키워드 팝업해 줘"],
    ["보색 강조", "핵심 단어만 보색", "'무조건 손해'만 프리셋 2번 보색으로 강조해 줘"],
    ["콜아웃 강조", "원·화살표 표시", "가격표 9,900원에 파란 콜아웃 띄워줘"],
    ["덕킹", "말할 때 BGM 감쇠", "말할 때 BGM 덕킹 강도를 더 낮춰줘"],
    ["후쉬 / 팝", "전환·등장 효과음", "장면 전환에 후쉬, 숫자에 팝 효과음 넣어줘"],
    ["사운드 컷", "반전 직전 BGM 정지", "32초 반전 직전 0.5초 사운드 컷 넣어줘"],
    ["초두 훅 교체", "앞 2초만 다른 후보로", "앞 2초만 후보 2번으로 교체해 줘"]];
  const PHASE = { pending: ["대기 패치 있음", "warn"], approved: ["최종 승인됨", "ok"], changed: ["승인 뒤 바뀜 · 재승인 필요", "warn"], reviewing: ["검토 중", "run"] };

  const S = { st: null, mode: null, draft: "", asks: null, answers: {}, reason: "", rb: "", abOpen: false, ab: null, busy: false, log: "", gen: null };
  const memKey = `review-ab:${JOB}:${VARIANT || "A"}`;
  S.abOpen = sessionStorage.getItem(memKey) === "1";

  function toast(msg, bad) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toast.t); toast.t = setTimeout(() => { t.className = "toast"; }, bad ? 5000 : 2600);
  }
  async function api(method, path, body) {
    const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    let data = null; try { data = await r.json(); } catch (e) { /* 본문 없음 */ }
    if (!r.ok) { const d = data && data.detail; throw new Error(typeof d === "string" ? d : JSON.stringify(d || r.statusText)); }
    return data;
  }
  async function act(fn) {
    if (S.busy) return; S.busy = true; draw();
    try { await fn(); } catch (e) { toast(e.message, true); } finally { S.busy = false; await load(); }
  }

  async function load() {
    try {
      S.st = await api("GET", API + Q);
      S.gen = S.st.generation;
      if (S.st.can_ab && (S.abOpen || S.st.phase === "approved")) S.ab = await api("GET", API + "/ab").catch(() => S.ab);
    } catch (e) { $("player").innerHTML = ""; $("side").innerHTML = `<div class="banner warn">${esc(e.message)}</div>`; return; }
    draw();
  }

  function setAb(open) { S.abOpen = open; sessionStorage.setItem(memKey, open ? "1" : "0"); }

  // ---------- 그리기 ----------
  function player(st) {
    const v = st.video;
    let h = `<div class="phone">${v.exists ? `<video id="vid" src="${esc(v.url)}" controls playsinline loop preload="metadata"></video>`
      : `<div class="none">렌더된 미리보기가 아직 없음${VARIANT ? "<br>(B버전 미리보기 렌더는 지원 전)" : ""}</div>`}</div>`;
    h += `<div class="rev"><span class="pill run">타임라인 r${st.revision}</span>`;
    if (v.exists) h += `<span class="pill ${v.stale ? "warn" : "ok"}">미리보기 ${v.revision != null ? "r" + v.revision : "판 모름"}${v.stale ? " · 옛 판" : ""}</span>`;
    if (st.approved_revision != null) h += `<span class="pill ${st.approved_revision === st.revision ? "ok" : "warn"}">승인 r${st.approved_revision}</span>`;
    h += `</div>`;
    if (v.exists && v.stale) h += `<div class="banner warn" style="margin-top:10px">이 영상은 r${v.revision} 기준이라 지금 타임라인(r${st.revision})과 다릅니다. ` +
      `<button class="btn sm" data-act="render">미리보기 다시 렌더</button></div>`;
    else if (v.exists) h += `<div class="row"><button class="btn sm" data-act="render">미리보기 다시 렌더</button></div>`;
    if (v.before) h += `<h3>수정 전 / 후</h3><div class="ba"><figure><figcaption>전 ${v.before.revision != null ? "r" + v.before.revision : ""}</figcaption>` +
      `<div class="phone"><video src="${esc(v.before.url)}" controls playsinline loop muted preload="metadata"></video></div></figure>` +
      `<figure><figcaption>후 ${v.revision != null ? "r" + v.revision : ""}</figcaption><div class="phone"><video src="${esc(v.url)}" controls playsinline loop muted preload="metadata"></video></div></figure></div>`;
    return h;
  }

  function diffHtml(d) {
    if (!d) return "";
    const li = (cls, sym, x) => `<li class="${cls}">${sym} ${esc(x.text)}${x.before ? `<span class="was">전: ${esc(x.before)}</span>` : ""}</li>`;
    const items = d.added.map((x) => li("add", "+", x)).concat(d.removed.map((x) => li("del", "−", x)), d.changed.map((x) => li("chg", "~", x)));
    if (d.fields.length) items.push(`<li class="chg">~ 편집 밖 변경: ${esc(d.fields.join(", "))}</li>`);
    return `<ul class="diff">${items.join("") || `<li>변경 요약 없음</li>`}</ul>`;
  }

  function editPanel() {
    const chips = CHIPS.map((c, i) => `<button class="chip" data-chip="${i}" title="${esc(c[1])}">${esc(c[0])}</button>`).join("");
    let h = `<div class="card"><h3 style="margin-top:0">어떻게 고칠까요? (일상어로)</h3>` +
      `<textarea id="draft" placeholder="예) 1초 지점에 20% 펀치인 걸어줘">${esc(S.draft)}</textarea>` +
      `<div class="small muted">용어 칩을 누르면 예시 문장이 들어갑니다.</div><div class="chips">${chips}</div>`;
    if (S.asks) {
      h += `<div class="q"><b>더 알려 주세요</b>` + S.asks.map((q, i) => {
        const m = /골라 주세요:\s*(.+)$/.exec(q);
        const pick = m ? m[1].split(/,\s*/).map((o) => `<button class="chip" data-pick="${i}" data-val="${esc(o)}">${esc(o)}</button>`).join("") : "";
        return `<div style="margin-top:8px">${esc(q)}${pick ? `<div class="chips">${pick}</div>` : ""}` +
          `<input class="ans" data-ans="${i}" value="${esc(S.answers[i] || "")}" placeholder="답"></div>`;
      }).join("") + `</div>`;
    }
    h += `<div class="row"><button class="btn" data-act="send-edit" ${S.busy ? "disabled" : ""}>${S.asks ? "답하고 다시 제안" : "수정 제안 받기"}</button>` +
      `<button class="btn sm" data-act="close">닫기</button></div>` +
      `<p class="small muted">제안은 '대기 패치'가 됩니다(타임라인은 바뀌지만 승인 전). 지시는 피드백 센터에도 연결됩니다.</p></div>`;
    return h;
  }

  function rejectPanel(st) {
    const pts = st.rollback_points.map((p) => `<label class="rb"><input type="radio" name="rb" value="${p.revision}" ${String(S.rb) === String(p.revision) ? "checked" : ""}>` +
      `r${p.revision} ${p.instruction ? "· " + esc(p.instruction) : "· 처음 판"}</label>`).join("");
    return `<div class="card"><h3 style="margin-top:0">${st.pending ? "대기 패치를 거부하고" : "이전 지점으로"} 되돌리기</h3>` +
      (st.pending ? `<label class="rb"><input type="radio" name="rb" value="" ${S.rb === "" ? "checked" : ""}>패치 전(r${st.pending.base_revision})으로 — 대기 패치 거부(Revoke)</label>` : "") +
      (pts ? `<div class="small muted" style="margin-top:6px">또는 더 이전 지점으로(Rollback)</div>${pts}` : "") +
      `<textarea id="reason" placeholder="거부 사유(선택, 피드백 센터에 남습니다)">${esc(S.reason)}</textarea>` +
      `<div class="row"><button class="btn" data-act="send-reject" ${S.busy || (!st.pending && S.rb === "") ? "disabled" : ""}>되돌리기</button>` +
      `<button class="btn sm" data-act="close">닫기</button></div></div>`;
  }

  function abBanner(st) {
    if (!st.can_ab || !S.ab || !(S.abOpen || st.phase === "approved")) return "";
    const running = ((S.ab.tasks || {}).running || []).filter((r) => r.kind === "ab").map((r) => r.key.replace("ab:", ""));
    const last = (S.ab.tasks || {}).last || {};
    const rows = S.ab.variants.map((v) => {
      const err = last["ab:" + v.type] && last["ab:" + v.type].status === "error" ? `<div class="small" style="color:var(--err)">${esc(last["ab:" + v.type].message)}</div>` : "";
      const btn = v.exists ? `<a class="btn sm" href="${esc(v.review_url || `/studio/${enc(JOB)}/review?variant=${enc(v.type)}`)}">B 검토 화면 열기 →</a>`
        : running.includes(v.type) ? `<span class="small"><span class="spin"></span>만드는 중…</span>`
          : `<button class="btn sm" data-ab="${esc(v.type)}" ${v.available === false || running.length ? "disabled" : ""}>B 만들기</button>`;
      return `<div class="card" style="margin:8px 0"><div class="row" style="margin:0"><b style="flex:1">${esc(v.label)}</b>${btn}</div>` +
        `<div class="small muted">${esc(v.help)}${v.available === false ? " — 지금은 만들 수 없음" : ""}</div>` +
        (v.description && v.description !== v.help ? `<div class="small">${esc(v.description)}</div>` : "") + err + `</div>`;
    }).join("");
    return `<div class="banner ab"><b>이 영상의 B버전을 만들어 볼까요?</b>` +
      `<div class="small muted">같은 소재로 다른 구성을 만들어 두 영상의 성과를 비교합니다. 건너뛰어도 됩니다.</div>${rows}` +
      `<div class="row"><button class="btn sm" data-act="ab-close">나중에</button></div></div>`;
  }

  function side(st) {
    const ph = PHASE[st.phase] || PHASE.reviewing;
    const p = st.pending;
    let h = `<h2>${VARIANT ? "B버전 검토" : "검토"} <span class="pill ${ph[1]}" style="font-size:13px;vertical-align:3px">${esc(ph[0])}</span></h2>` +
      `<div class="small muted">편집 ${st.edit_count}개 · ${st.duration_sec != null ? st.duration_sec + "초" : ""}${st.approved_at ? " · 승인 " + esc(st.approved_at.replace("T", " ").slice(0, 16)) : ""}</div>`;
    if (p) h += `<div class="card hot" style="margin-top:12px"><b>대기 패치 ${esc(p.id)}</b> <span class="muted small">r${p.base_revision} → r${p.result_revision}</span>` +
      `<div style="margin:4px 0">${esc(p.instruction)}</div>${diffHtml(st.diff)}</div>`;
    const dis = S.busy ? "disabled" : "";
    const approved = !p && st.phase === "approved";
    h += `<div class="three"><button class="btn big ok" data-act="approve" ${dis || approved ? "disabled" : ""}>${p ? "승인" : approved ? "승인됨" : "최종 승인"}<small>${p ? "패치를 확정" : "이대로 확정"}</small></button>` +
      `<button class="btn big edit ${S.mode === "edit" ? "on" : ""}" data-act="mode-edit" ${dis}>수정<small>말로 고치기</small></button>` +
      `<button class="btn big no ${S.mode === "reject" ? "on" : ""}" data-act="mode-reject" ${dis}>거부<small>되돌리기</small></button></div>`;
    if (st.undo.available) h += `<div class="row"><button class="btn sm revoke" data-act="revoke" ${dis}>Revoke(승인 취소)</button>` +
      `<span class="small muted">${esc(st.undo.label)}을(를) 승인 직전 상태로</span></div>`;
    if (S.mode === "edit") h += editPanel();
    if (S.mode === "reject") h += rejectPanel(st);
    h += abBanner(st);
    if (!st.can_ab && st.ab) h += "";
    if (st.can_ab && st.ab.length && !abBanner(st)) h += `<h3>B버전</h3>` + st.ab.map((v) => `<div><a href="${esc(v.review_url)}">${esc(v.variant)}</a> <span class="muted small">r${v.revision} · ${esc((PHASE[v.phase] || [""])[0])}</span></div>`).join("");
    if (VARIANT) h += `<p><a href="/studio/${enc(JOB)}/review">← A(원본) 검토 화면</a></p>`;
    const hist = st.patches.slice().reverse().map((x) => `<div><b>${esc(x.id)}</b> ${esc(x.status)} r${x.base_revision}→r${x.result_revision} · ${esc(x.instruction)}</div>`).join("");
    h += `<h3>패치 이력</h3><div class="hist">${hist || `<div>없음</div>`}` +
      (st.rollbacks || []).map((r) => `<div>Rollback r${r.from_revision} → r${r.to_revision}</div>`).join("") + `</div>`;
    return h;
  }

  function genBanner() {
    const el = $("gen"), g = S.gen || {}, t = (S.st && S.st.tasks) || {};
    const run = g.running || ((t.running || []).find((r) => r.kind === "render") || {}).kind;
    if (run) { el.className = "gen"; el.hidden = false; el.innerHTML = `<span class="spin"></span><b>미리보기 렌더</b> · ${esc(S.log || "시작")}`; }
    else if (g.last && g.last.step === "렌더" && g.last.status === "error") { el.className = "gen err"; el.hidden = false; el.innerHTML = `렌더 실패: ${esc(g.last.message)}`; }
    else el.hidden = true;
  }

  function draw() {
    const st = S.st; if (!st) return;
    $("jobId").textContent = JOB;
    const vt = $("variantTag"); vt.hidden = !VARIANT; vt.textContent = VARIANT ? `B · ${VARIANT}` : "";
    $("wizLink").href = `/studio/${enc(JOB)}?step=${enc("렌더")}`;
    $("dashLink").href = `/dashboard#job=${enc(JOB)}`;
    const keep = document.activeElement && document.activeElement.id;
    const vid = $("vid"), vtime = vid && !vid.paused ? vid.currentTime : null;
    $("player").innerHTML = player(st);
    $("side").innerHTML = side(st);
    genBanner();
    if (vtime != null && $("vid")) { $("vid").currentTime = vtime; $("vid").play().catch(() => {}); }
    if (keep && $(keep)) $(keep).focus();
  }

  // ---------- 동작 ----------
  document.addEventListener("input", (e) => {
    if (e.target.id === "draft") S.draft = e.target.value;
    else if (e.target.id === "reason") S.reason = e.target.value;
    else if (e.target.dataset && e.target.dataset.ans != null) S.answers[e.target.dataset.ans] = e.target.value;
  });
  document.addEventListener("change", (e) => { if (e.target.name === "rb") { S.rb = e.target.value; draw(); } });

  function fullInstruction() {
    let t = S.draft.trim();
    if (S.asks) t += "\n" + S.asks.map((q, i) => `[되묻기 답] ${q} → ${(S.answers[i] || "").trim() || "(답 없음)"}`).join("\n");
    return t;
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("button, a"); if (!b) return;
    if (b.dataset.chip != null) { const c = CHIPS[+b.dataset.chip]; S.draft = S.draft.trim() ? S.draft.trim() + " / " + c[2] : c[2]; draw(); return; }
    if (b.dataset.pick != null) { S.answers[b.dataset.pick] = b.dataset.val; draw(); return; }
    if (b.dataset.ab) { act(async () => { await api("POST", API + "/ab", { kind: b.dataset.ab }); toast("B버전을 만드는 중…"); }); return; }
    const a = b.dataset.act; if (!a) return;
    if (a === "approve") act(async () => {
      const r = await api("POST", `${API}/approve${Q}`); S.mode = null; if (r.offer_ab) setAb(true);
      toast(r.action === "patch" ? "패치를 승인했습니다" : "최종 승인했습니다");
    });
    else if (a === "revoke") act(async () => { const r = await api("POST", `${API}/revoke${Q}`); setAb(false); toast(`승인 취소: ${r.label}`); });
    else if (a === "mode-edit") { S.mode = S.mode === "edit" ? null : "edit"; draw(); }
    else if (a === "mode-reject") { S.mode = S.mode === "reject" ? null : "reject"; S.rb = S.st.pending ? "" : (S.st.rollback_points[0] || {}).revision; draw(); }
    else if (a === "close") { S.mode = null; S.asks = null; draw(); }
    else if (a === "ab-close") { setAb(false); S.ab = null; load(); }
    else if (a === "render") act(async () => { await api("POST", `${API}/render${Q}`); S.log = "시작"; toast("미리보기를 다시 렌더합니다"); });
    else if (a === "send-edit") act(async () => {
      if (!S.draft.trim()) throw new Error("어떻게 고칠지 적어 주세요");
      const r = await api("POST", `${API}/revise${Q}`, { instruction: fullInstruction() });
      if (r.status === "needs_clarification") { if (!S.asks || S.asks.join() !== r.questions.join()) S.answers = {}; S.asks = r.questions; toast("몇 가지만 더 알려 주세요"); return; }
      S.draft = ""; S.asks = null; S.answers = {}; S.mode = null; setAb(false); S.log = "시작";
      toast(`수정 제안 ${r.patch.id} 완료` + (r.render.started ? " · 미리보기 렌더 시작" : ` · 렌더 안 함(${r.render.reason})`));
    });
    else if (a === "send-reject") act(async () => {
      const to = S.rb === "" || S.rb == null ? null : Number(S.rb);
      const r = await api("POST", `${API}/reject${Q}`, { reason: S.reason, to_revision: to });
      S.reason = ""; S.mode = null; setAb(false);
      toast(r.action === "revoke" ? "대기 패치를 거부했습니다" : `r${to}로 되돌렸습니다`);
    });
  });

  // ---------- SSE ----------
  let timer = null;
  function later() { clearTimeout(timer); timer = setTimeout(load, 250); }
  function live() {
    const es = new EventSource(`/events?job_id=${enc(JOB)}`), dot = $("live");
    es.onopen = () => { dot.className = "live on"; dot.lastChild.textContent = "실시간"; load(); };
    es.onerror = () => { dot.className = "live off"; dot.lastChild.textContent = "끊김 · 재연결 중"; };
    ["timeline", "feedback", "review"].forEach((t) => es.addEventListener(t, (m) => {
      const d = JSON.parse(m.data);
      if (t === "review" && d.phase === "progress") { S.log = d.message; genBanner(); return; }
      if (t === "timeline" && d.action === "ab_created") toast(`B버전(${d.variant})이 만들어졌습니다`);
      if (t === "review" && d.phase === "error") toast(d.message, true);
      later();
    }));
    es.addEventListener("wizard", (m) => {
      const d = JSON.parse(m.data);
      if (d.step !== "렌더") return;
      if (d.phase === "progress") { S.log = d.message; genBanner(); return; }
      if (d.phase === "done") toast("미리보기 렌더 완료");
      if (d.phase === "error") toast("렌더 실패: " + d.message, true);
      later();
    });
  }
  load(); live();
})();
