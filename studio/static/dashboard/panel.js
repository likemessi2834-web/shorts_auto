/* 오른쪽 상세 패널: 노드 하나의 결과물·이력 (#126), 탭 상세|첨부|피드백 (#128)|감독 (#129). 전역 Panel. */
(function () {
  "use strict";
  const { esc, pill, fmtTime, fmtDur, ICONS, COLORS, STATUS } = window.Graph;

  const sec = (title, body) => (body ? `<div class="sec"><h4>${esc(title)}</h4>${body}</div>` : "");
  const kv = (rows) => {
    const r = rows.filter(([, v]) => v !== undefined && v !== null && v !== "");
    return r.length ? `<dl class="kv">${r.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>` : "";
  };
  const tag = (t, cls) => `<span class="tag t-${esc(cls || t)}">${esc(t)}</span>`;
  const size = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`);

  function files(list) {
    if (!list || !list.length) return "";
    return `<ul class="files">${list.map((f) => `<li><code>media/${esc(f.path)}</code>` +
      `<span>${size(f.bytes)} · ${esc(fmtTime(f.mtime))}</span></li>`).join("")}</ul>`;
  }

  function element(e) {
    const hist = (e.history || []).map((h) => `<div class="small">${tag(h.action)}r${h.round} 1순위 '${esc(h.agent_pick.label)}'` +
      (h.chosen ? ` → '${esc(h.chosen.label)}'` : "") + ` <span class="muted">${esc(fmtTime(h.at))}</span></div>`).join("");
    const rej = (e.rejections || []).map((r) => `<p class="reason small">반려: ${esc(r)}</p>`).join("");
    const st = { "선택 완료": "완료", "후보 준비": "진행", "재생성": "진행", "생성 중": "대기", "스타일 바꾸기": "오류" }[e.state];
    return `<div class="box"><div class="box-h">${esc(e.name)}<span class="pill p-${STATUS[st] || "wait"}">${esc(e.state)}</span></div>` +
      kv([["선택", e.selected ? esc(e.selected.label) + ` <span class="muted small">(${esc(e.selected.id)})</span>` : ""],
        ["에이전트 1순위", e.agent_pick ? esc(e.agent_pick.label) : ""], ["선정 이유", e.reason ? esc(e.reason) : ""],
        ["라운드", e.round ? String(e.round) : ""]]) + hist + rej + files(e.files) + "</div>";
  }

  function timeline(t) {
    if (!t) return "";
    const head = kv([["현재 리비전", `r${t.revision}`], ["최종 승인", t.approved_revision != null
      ? `r${t.approved_revision} <span class="muted small">${esc(fmtTime(t.approved_at))}</span>` : "아직"],
    ["되돌릴 지점", t.lineage.slice(1).map((r) => `r${r}`).join(" · ") || "-"]]);
    const patches = t.patches.slice().reverse().map((p) => `<div class="box"><div class="box-h"><span>${esc(p.id)} ` +
      `<span class="muted small">r${p.base_revision} → r${p.result_revision}</span></span>${tag(p.status)}</div>` +
      `<div>${esc(p.instruction)}</div>` +
      (p.revise_instruction ? `<p class="reason small">재지시: ${esc(p.revise_instruction)}</p>` : "") +
      (p.rollback_to_revision != null ? `<p class="small">${tag("Rollback", "rb")}r${p.rollback_to_revision}로</p>` : "") +
      `<div class="muted small">${esc(fmtTime(p.created_at))}${p.decided_at ? " → " + esc(fmtTime(p.decided_at)) : ""}` +
      `${p.ops ? " · " + esc(p.ops.join(", ")) : ""}</div></div>`).join("");
    const rbs = (t.rollbacks || []).map((r) => `<div class="small">${tag("Rollback", "rb")}r${r.from_revision} → r${r.to_revision} ` +
      `<span class="muted">${esc(fmtTime(r.at))}</span></div>`).join("");
    return head + sec(`패치 이력 ${t.patches.length}건 (최근 순)`, patches) + sec("Rollback", rbs);
  }

  function jobDetail(n, jobId) {
    const d = n.detail || {};
    let h = "";
    if (d.error) h += sec("오류", `<p class="reason">${esc(d.error)}</p>`);
    if (d.material) h += sec("소재", kv([["제목", esc(d.material.title)], ["종류", d.material.kind === "inbox" ? "인박스 카드" : "직접 입력"],
      ["출처", esc(d.material.source || "")], ["카드 id", esc(d.material.id || "")],
      ["키워드", esc((d.material.keywords || []).join(", "))], ["수집", d.card ? esc(fmtTime(d.card.collected_at)) : ""]]));
    if (d.inbox_count != null) h += sec("인박스", kv([["카드 수", String(d.inbox_count)]]));
    if (d.structure) h += sec("주제·구성", kv([["형식", esc(d.format)], ["구성", esc(d.structure.name)], ["이유", esc(d.structure.reason || "")],
      ["주제", esc(d.topic || "")]]) + (d.beats || []).map((b) => `<div class="small">${b.order}. ${esc(b.name)} ` +
      `<span class="muted">${b.start_s}–${b.end_s}초</span></div>`).join(""));
    if (d.wizard) h += sec("위자드", kv([["현재 단계", esc(d.wizard.current || "-")],
      ["위치", d.wizard.position != null ? `${d.wizard.position + 1} / ${d.wizard.total}` : "-"]]));
    if (d.chips) h += sec("연출 묶음", `<div class="chips">${d.chips.map((c) =>
      `<span class="chip c-${STATUS[c.status] || "wait"}">${esc(c.label)} · ${esc(c.status)}</span>`).join("")}</div>`);
    if (d.elements && d.elements.length) h += sec("요소", d.elements.map(element).join(""));
    if (d.source && d.source.length) h += sec("영상 소스", d.source.map(element).join(""));
    if (d.tts_input && d.tts_input.length) h += sec("TTS 입력", files(d.tts_input));
    if (d.alignment) h += sec("정렬", d.alignment.length ? files(d.alignment) : `<p class="muted">alignment.json 없음</p>`);
    if (d.timeline) h += timeline(d.timeline);
    if (d.variants) h += d.variants.map((v) => sec(`B버전 · ${v.variant}`, `<div class="box"><div class="box-h">${esc(v.variant)}${pill(v.status)}</div>` +
      `<a class="wizlink" href="/studio/${encodeURIComponent(jobId)}/review?variant=${encodeURIComponent(v.variant)}">B 검토 화면 열기 →</a>` +
      (v.record ? kv([["변주", esc((v.record.variation || {}).description || (v.record.variation || {}).type || "")],
        ["A/B 상태", esc(v.record.status || "")], ["만든 시각", esc(fmtTime(v.record.created_at))]]) : "") +
      "</div>" + timeline(v.timeline) + files(v.files))).join("");
    if (d.preselection_actions) {
      const a = d.preselection_actions;
      h += sec("RSI 학습 데이터", `<div class="row">${["수락", "교체", "반려"].map((k) => tag(`${k} ${a[k] || 0}`, k)).join("")}</div>` +
        (d.rejections || []).map((r) => `<p class="reason small">${esc(r.element)}: ${esc(r.reason)}</p>`).join(""));
      h += sec("A/B 결과", (d.ab_results || []).map((r) => `<pre class="json">${esc(JSON.stringify(r, null, 2))}</pre>`).join("") ||
        `<p class="muted">아직 없음</p>`);
      if (d.style_preferences) h += sec("다음 영상 연출 제안", kv([["반영 파일", `<code>${esc(d.style_preferences.path)}</code>`],
        ["있음", d.style_preferences.exists ? "예" : "아니오"]]));
    }
    if (d.note) h += sec("메모", `<p class="muted">${esc(d.note)}</p>`);
    if (d.files && d.files.length) h += sec(`파일 ${d.files.length}개`, files(d.files));
    return h || `<p class="muted">기록 없음</p>`;
  }

  function overviewDetail(n, jobs) {
    const rows = Object.keys(STATUS).filter((k) => n.counts[k]).map((k) => [k, String(n.counts[k])]);
    const here = jobs.filter((j) => j.current === n.id);
    const list = (arr) => arr.map((j) => `<div class="box"><div class="box-h"><span class="joblink" data-job="${esc(j.id)}">${esc(j.id)}</span>` +
      `${pill(j.statuses[n.id])}</div><div class="muted small">${esc(j.channel)} · ${esc(j.date)} · job ${esc(j.status)}</div></div>`).join("");
    const fb = jobs.filter((j) => j.feedback_open).map((j) => [esc(j.id), `열린 피드백 ${j.feedback_open}`]);
    return sec("상태별 job 수", kv(rows) || `<p class="muted">job 없음</p>`) +
      (n.feedback_open ? sec(`열린 피드백 ${n.feedback_open}개 (이 단계)`, `<p class="small muted">job을 열어 '피드백' 탭에서 확인</p>`) : "") +
      sec("열린 피드백 (전체 job)", kv(fb) || `<p class="muted">없음</p>`) +
      sec(`여기 머무는 job ${here.length}개`, list(here) || `<p class="muted">없음</p>`) +
      sec("최근 job 전체", list(jobs));
  }

  // 탭: 상세 | 첨부 | 피드백 (#128). job 화면에서만 첨부·피드백.
  function tabsHtml(node, ctx) {
    if (ctx.mode === "overview") return "";
    const c = (node.notes && node.notes.counts) || {};
    const t = (id, label, n, hot) => `<button class="ptab${ctx.tab === id ? " on" : ""}" data-tab="${id}">${label}` +
      `${n ? `<span class="cnt${hot ? " hot" : ""}">${n}</span>` : ""}</button>`;
    return t("detail", "상세") + t("attach", `${window.Notes.IC.clip}첨부`, c.attachments) +
      t("feedback", `${window.Notes.IC.chat}피드백`, c.feedback_open, true) +
      t("supervisor", supLabel(node), 0);
  }

  // 감독 탭 이름: 마지막 판정 색 점 (#129)
  function supLabel(node) {
    const last = ((node.notes && node.notes.feedback) || []).filter((f) => f.author === "supervisor")
      .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))[0];
    const cls = { "통과": "ok", "주의": "warn", "반려": "bad" }[last && last.verdict] || "none";
    return `<i class="dot v-${cls}"></i>감독`;
  }

  // 다시 그려도 쓰던 입력값·포커스·열린 편집 상자는 남긴다
  function keepInputs(body, render) {
    const vals = {}, act = document.activeElement, focus = act && body.contains(act) && act.dataset.keep;
    body.querySelectorAll("[data-keep]").forEach((el) => { vals[el.dataset.keep] = el.value; });
    const opened = [...body.querySelectorAll("details.edit[open] [data-id]")].map((el) => el.dataset.id);
    render();
    body.querySelectorAll("[data-keep]").forEach((el) => { if (vals[el.dataset.keep]) el.value = vals[el.dataset.keep]; });
    opened.forEach((id) => { const el = body.querySelector(`details.edit [data-id="${id}"]`); if (el) el.closest("details").open = true; });
    if (focus) { const el = body.querySelector(`[data-keep="${focus}"]`); if (el) el.focus(); }
  }

  // 노드 → 순차 위자드 단계 (#95). 연출 노드는 위자드가 머문 연출 요소로.
  const WIZ = { inbox: "소재", topic: "기획", script: "훅", tts: "음성", direction: "자막 스타일", render: "렌더" };
  function wizLink(node, jobId) {
    const step = node.id === "direction" ? ((node.detail || {}).wizard || {}).current || WIZ.direction : WIZ[node.id];
    return step ? `<a class="wizlink" href="/studio/${encodeURIComponent(jobId)}?step=${encodeURIComponent(step)}">위자드에서 열기 →</a>` : "";
  }

  // 렌더·3지선다 노드 → 9:16 검토 화면 (#137)
  function reviewLink(node, jobId) {
    return node.id === "render" || node.id === "approval" || node.id === "ab"
      ? `<a class="wizlink" href="/studio/${encodeURIComponent(jobId)}/review">검토 화면 열기 →</a>` : "";
  }

  function show(panel, head, body, node, ctx, tabs) {
    const overview = ctx.mode === "overview";
    const meta = overview ? "" : `<div class="row small muted" style="margin-top:6px">${pill(node.status)}` +
      `${node.started_at ? `<span>시작 ${esc(fmtTime(node.started_at))}</span>` : ""}` +
      `${node.updated_at ? `<span>마지막 ${esc(fmtTime(node.updated_at))}</span>` : ""}` +
      `${node.duration_sec != null ? `<span>걸린 시간 ${esc(fmtDur(node.duration_sec))}</span>` : ""}</div>`;
    // 지도 노드(#143)는 node.map·node.mapHtml(설명·태그·열기 링크)을 함께 받는다. 위자드·검토 링크는 mapHtml이 대신한다.
    const links = node.map ? "" : wizLink(node, ctx.jobId) + reviewLink(node, ctx.jobId);
    head.innerHTML = `<div class="icon" style="background:${COLORS[node.id] || "#555"}">${ICONS[node.id] || ""}</div>` +
      `<div><div class="title">${esc(node.label)}</div><div class="small muted">${esc(overview ? "전체 보기" : ctx.jobId)}</div>${meta}` +
      `${!overview && node.summary ? `<div class="small" style="margin-top:6px">${esc(node.summary)}</div>` : ""}` +
      `${overview ? "" : links}${node.mapHtml || ""}</div>` +
      `<button class="panel-close" title="닫기" data-close>×</button>`;
    tabs.innerHTML = tabsHtml(node, ctx);
    tabs.hidden = overview;
    const tab = overview ? "detail" : ctx.tab;
    keepInputs(body, () => {
      body.innerHTML = tab === "attach" ? window.Notes.attachTab(node, ctx)
        : tab === "feedback" ? window.Notes.feedbackTab(node, ctx)
          : tab === "supervisor" ? window.Supervisor.tab(node, ctx)
          : overview ? overviewDetail(node, ctx.jobs) : jobDetail(node, ctx.jobId);
    });
    panel.classList.add("open");
  }

  window.Panel = { show, keepInputs, hide: (panel) => panel.classList.remove("open") };
})();
