/* 노드 그래프: 아이콘·배치·카드·연결선·이동/확대 (#126). 전역 Graph. 의존성 없음. */
(function () {
  "use strict";
  const P = (d) => `<svg viewBox="0 0 24 24">${d}</svg>`;
  const ICONS = {
    inbox: P('<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h5l1.5 3h5L16 13h5"/>'),
    topic: P('<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>'),
    script: P('<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 12h7M9 16h5"/>'),
    tts: P('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>'),
    direction: P('<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>'),
    render: P('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4"/>'),
    approval: P('<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.5 2.5L16 9.5"/>'),
    ab: P('<path d="M6 3v6a4 4 0 0 0 4 4h4a4 4 0 0 1 4 4v4M18 3v6a4 4 0 0 1-4 4"/><path d="M4 5l2-2 2 2M16 5l2-2 2 2"/>'),
    upload: P('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
    capture: P('<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>'),
    rsi: P('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/><path d="M14 8l3-3 3 3"/>'),
  };
  const COLORS = {
    inbox: "#6b7cff", topic: "#f2a93b", script: "#ff6d5a", tts: "#e05bd0", direction: "#9b6bff", render: "#2bb3c0",
    approval: "#34c98a", ab: "#f06292", upload: "#ff4d4d", capture: "#4f8cff", rsi: "#c0a43a",
  };
  const STATUS = { "대기": "wait", "진행": "run", "완료": "done", "오류": "err", "준비 중": "soon" };
  const ROW1 = ["inbox", "topic", "script", "tts", "direction", "render"];
  const ROW2 = ["approval", "ab", "upload", "capture", "rsi"]; // 오른쪽 → 왼쪽(뱀 모양)
  const COL = 290, ROW_Y = 360, NODE_W = 226;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pill = (status) => `<span class="pill p-${STATUS[status] || "wait"}">${esc(status)}</span>`;

  function fmtTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d)) return iso;
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  function fmtDur(sec) {
    if (sec == null) return "";
    if (sec < 60) return `${sec}초`;
    const m = Math.round(sec / 60);
    if (m < 60) return `${m}분`;
    const h = Math.floor(m / 60);
    return h < 48 ? `${h}시간 ${m % 60}분` : `${Math.floor(h / 24)}일 ${h % 24}시간`;
  }

  function position(id) {
    const i = ROW1.indexOf(id);
    if (i >= 0) return { x: i * COL, y: 0, row: 1 };
    const j = ROW2.indexOf(id);
    return { x: (ROW1.length - 1 - j) * COL, y: ROW_Y, row: 2 };
  }

  // ---------- 카드 ----------
  function jobCard(n, idx) {
    const t = n.status === "완료" && n.duration_sec != null
      ? `${fmtTime(n.updated_at)} · ${fmtDur(n.duration_sec)}`
      : fmtTime(n.updated_at || n.started_at);
    let extra = "";
    const d = n.detail || {};
    if (n.id === "direction" && d.chips) {
      extra = `<div class="chips">${d.chips.map((c) =>
        `<span class="chip c-${STATUS[c.status] || "wait"}" title="${esc(c.elements.join(", "))} · ${esc(c.status)}">${esc(c.label)}</span>`).join("")}</div>`;
    } else if (n.id === "approval" && d.timeline) {
      const c = d.timeline.counts;
      extra = `<div class="counts"><span>승인<b>${c["승인"]}</b></span><span>거부<b>${c["거부"]}</b></span>` +
        `<span>수정<b>${c["수정"]}</b></span><span>Rollback<b>${d.timeline.rollbacks.length}</b></span>` +
        `<span>r<b>${d.timeline.revision}</b></span></div>`;
    } else if (n.id === "ab" && d.variants && d.variants.length) {
      extra = `<div class="chips">${d.variants.map((v) =>
        `<span class="chip c-${STATUS[v.status] || "wait"}">B · ${esc(v.variant)}</span>`).join("")}</div>`;
    }
    return { pill: pill(n.status), summary: n.summary, time: t, extra, step: idx + 1 };
  }

  function overviewCard(n, total, idx) {
    const c = n.counts;
    const segs = [["완료", "var(--done)"], ["진행", "var(--run)"], ["오류", "var(--err)"], ["대기", "var(--wait)"], ["준비 중", "var(--soon)"]]
      .filter(([k]) => c[k]).map(([k, col]) => `<i style="width:${(100 * c[k]) / Math.max(total, 1)}%;background:${col}" title="${k} ${c[k]}"></i>`).join("");
    const counts = Object.keys(STATUS).filter((k) => c[k]).map((k) => `<span>${esc(k)}<b>${c[k]}</b></span>`).join("");
    const here = n.here.length;
    return {
      pill: here ? `<span class="pill p-run">여기 ${here}개</span>` : `<span class="pill p-wait">0개</span>`,
      summary: here ? n.here.join(", ") : "머무는 job 없음", time: "", step: idx + 1,
      extra: `<div class="bar-mini">${segs}</div><div class="counts">${counts}</div>`,
    };
  }

  // 첨부·열린 피드백 배지 (#128)
  const B = (d) => `<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const CLIP = B('<path d="M21 12.5l-8.5 8.5a5 5 0 0 1-7-7L14 5.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4L15.5 8.6"/>');
  const CHAT = B('<path d="M4 5h16v11H9l-5 4z"/>');
  function badges(n, overview, extra) { // extra: 감독 배지 등 (#129)
    const c = overview ? { feedback_open: n.feedback_open } : (n.notes && n.notes.counts) || {};
    let h = extra || "";
    if (c.attachments) h += `<span class="badge b-att" title="첨부 ${c.attachments}개">${CLIP}${c.attachments}</span>`;
    if (c.feedback_open) h += `<span class="badge b-fb" title="열린 피드백 ${c.feedback_open}개">${CHAT}${c.feedback_open}</span>`;
    return h ? `<div class="badges">${h}</div>` : "";
  }

  function render(container, data, opts) {
    const overview = opts.mode === "overview";
    const total = overview ? data.total : 0;
    container.innerHTML = data.nodes.map((n, idx) => {
      const pos = position(n.id);
      const c = overview ? overviewCard(n, total, idx) : jobCard(n, idx);
      const cls = ["node"];
      if (!overview) cls.push(`s-${STATUS[n.status] || "wait"}`);
      if (!overview && data.current === n.id) cls.push("current");
      if (opts.selected === n.id) cls.push("sel");
      return `<div class="${cls.join(" ")}" data-id="${esc(n.id)}" style="left:${pos.x}px;top:${pos.y}px">
        <span class="port l"></span><span class="port r"></span>
        <div class="head"><div class="icon" style="background:${COLORS[n.id] || "#555"}">${ICONS[n.id] || ""}</div>
          <div><div class="step">STEP ${c.step}</div><div class="title">${esc(n.label)}</div></div></div>
        <div class="meta">${c.pill}<span class="time">${esc(c.time)}</span></div>
        <div class="summary" title="${esc(c.summary)}">${esc(c.summary)}</div>${c.extra}${badges(n, overview, opts.badge ? opts.badge(n) : "")}</div>`;
    }).join("");
  }

  // ---------- 연결선 ----------
  function box(container, id) {
    const el = container.querySelector(`.node[data-id="${id}"]`);
    return el && { x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight, row: position(id).row };
  }

  function edgePath(a, b) {
    if (a.row === 1 && b.row === 1) { // 왼쪽 → 오른쪽
      const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x - 4, y2 = b.y + b.h / 2, k = (x2 - x1) / 2;
      return `M${x1},${y1} C${x1 + k},${y1} ${x2 - k},${y2} ${x2},${y2}`;
    }
    if (a.row === 2 && b.row === 2) { // 오른쪽 → 왼쪽
      const x1 = a.x, y1 = a.y + a.h / 2, x2 = b.x + b.w + 4, y2 = b.y + b.h / 2, k = (x1 - x2) / 2;
      return `M${x1},${y1} C${x1 - k},${y1} ${x2 + k},${y2} ${x2},${y2}`;
    }
    // 1행 끝 → 2행 시작: 오른쪽으로 크게 돌아 내려온다
    const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x + b.w + 4, y2 = b.y + b.h / 2, r = 90;
    return `M${x1},${y1} C${x1 + r},${y1} ${x2 + r},${y2} ${x2},${y2}`;
  }

  function loopPath(a, b) { // RSI(2행) 위 → 연출 요소(1행) 아래, 점선
    const x1 = a.x + a.w / 2, y1 = a.y - 4, x2 = b.x + b.w / 2, y2 = b.y + b.h + 4;
    const my = (y1 + y2) / 2;
    return { d: `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`, lx: (x1 + x2) / 2, ly: my };
  }

  function drawEdges(svg, layer, container, data, opts) {
    const st = {};
    if (opts.mode !== "overview") data.nodes.forEach((n) => { st[n.id] = n.status; });
    let out = "", maxX = 0, maxY = 0;
    for (const e of data.edges) {
      const a = box(container, e.from), b = box(container, e.to);
      if (!a || !b) continue;
      maxX = Math.max(maxX, a.x + a.w, b.x + b.w); maxY = Math.max(maxY, a.y + a.h, b.y + b.h);
      if (e.loop) {
        const p = loopPath(a, b), w = e.label.length * 12 + 18;
        out += `<path class="edge loop" d="${p.d}" marker-end="url(#arrow-loop)"/>` +
          `<rect class="edge-label-bg" x="${p.lx - w / 2}" y="${p.ly - 12}" width="${w}" height="22" rx="6"/>` +
          `<text class="edge-label" x="${p.lx}" y="${p.ly + 4}" text-anchor="middle">↺ ${esc(e.label)}</text>`;
        continue;
      }
      let cls = "edge", mk = "arrow";
      if (st[e.from] === "완료" && st[e.to] === "완료") { cls += " done"; mk = "arrow-done"; }
      else if (st[e.from] === "완료" && (st[e.to] === "진행" || data.current === e.to)) { cls += " active"; mk = "arrow-active"; }
      out += `<path class="${cls}" d="${edgePath(a, b)}" marker-end="url(#${mk})"/>`;
    }
    layer.innerHTML = out;
    svg.setAttribute("width", maxX + 200); svg.setAttribute("height", maxY + 100);
  }

  // ---------- 이동·확대 ----------
  function viewport(canvas, world) {
    const v = { x: 60, y: 60, k: 1 };
    const apply = () => {
      world.style.transform = `translate(${v.x}px,${v.y}px) scale(${v.k})`;
      canvas.style.backgroundPosition = `${v.x}px ${v.y}px`;
      canvas.style.backgroundSize = `${22 * v.k}px ${22 * v.k}px`;
    };
    const zoomAt = (k, cx, cy) => {
      k = Math.min(2, Math.max(0.25, k));
      v.x = cx - ((cx - v.x) * k) / v.k; v.y = cy - ((cy - v.y) * k) / v.k; v.k = k; apply();
    };
    let drag = null;
    canvas.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || ev.target.closest(".node")) return;
      drag = { sx: ev.clientX, sy: ev.clientY, x: v.x, y: v.y };
      canvas.setPointerCapture(ev.pointerId); canvas.classList.add("drag");
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!drag) return;
      v.x = drag.x + ev.clientX - drag.sx; v.y = drag.y + ev.clientY - drag.sy; apply();
    });
    const end = () => { drag = null; canvas.classList.remove("drag"); };
    canvas.addEventListener("pointerup", end); canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const r = canvas.getBoundingClientRect();
      zoomAt(v.k * Math.exp(-ev.deltaY * 0.0015), ev.clientX - r.left, ev.clientY - r.top);
    }, { passive: false });
    return {
      zoomBy(f) { const r = canvas.getBoundingClientRect(); zoomAt(v.k * f, r.width / 2, r.height / 2); },
      fit(nodesEl, rightInset) {
        const els = [...nodesEl.querySelectorAll(".node")];
        if (!els.length) return;
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        for (const el of els) {
          x0 = Math.min(x0, el.offsetLeft); y0 = Math.min(y0, el.offsetTop - 14);
          x1 = Math.max(x1, el.offsetLeft + el.offsetWidth + 100); y1 = Math.max(y1, el.offsetTop + el.offsetHeight);
        }
        const r = canvas.getBoundingClientRect(), pad = 48, w = r.width - (rightInset || 0);
        const k = Math.min(1.25, Math.max(0.25, Math.min((w - 2 * pad) / (x1 - x0), (r.height - 2 * pad) / (y1 - y0))));
        v.k = k; v.x = (w - (x1 - x0) * k) / 2 - x0 * k; v.y = (r.height - (y1 - y0) * k) / 2 - y0 * k; apply();
      },
      apply,
    };
  }

  window.Graph = { ICONS, COLORS, STATUS, NODE_W, esc, pill, fmtTime, fmtDur, render, drawEdges, viewport };
})();
