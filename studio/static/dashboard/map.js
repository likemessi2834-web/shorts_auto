/* 전 과정 지도 (#143): 점선 영역·세부 영역·노드 카드·연결선(실선=작업 순서, 보라 점선=배운 것이 돌아가는 길). 전역 FlowMap.
   데이터는 /flow/jobs/{id}·/flow/overview 의 map. 의존: Graph(esc·pill·STATUS). 빌드·CDN 없음. */
(function () {
  "use strict";
  const { esc, pill, STATUS } = window.Graph;
  const AVAIL = { have: "있음", part: "일부", none: "준비 중" };
  const SEGS = [["완료", "var(--done)"], ["진행", "var(--run)"], ["오류", "var(--err)"], ["대기", "var(--wait)"], ["준비 중", "var(--soon)"]];

  // ---------- 링크 ----------
  function link(m, jobId) { // → {href} | {panel} | null
    if (!m.link) return null;
    if (m.link.startsWith("panel:")) return { panel: m.link.slice(6), label: m.link_label };
    let href = m.link;
    if (href.includes("{job}")) {
      if (!jobId) { if (!href.includes("?job={job}")) return null; href = href.replace("?job={job}", ""); }
      else href = href.replace(/\{job\}/g, encodeURIComponent(jobId));
    }
    return { href, label: m.link_label };
  }
  function linkHtml(m, jobId) {
    const l = link(m, jobId);
    if (!l) return "";
    return l.panel ? `<button class="wizlink maplink" data-mappanel="${esc(l.panel)}">${esc(l.label)} 열기 →</button>`
      : `<a class="wizlink maplink" href="${esc(l.href)}">${esc(l.label)} 열기 →</a>`;
  }

  const tags = (m) => (m.tags.length ? `<div class="mn-tags">${m.tags.map((t) => `<span class="mt t-${esc(t.kind)}">${esc(t.text)}</span>`).join("")}</div>` : "");
  const pools = (m) => (m.pool.length ? `<div class="mn-pool">${m.pool.map((p) =>
    `<span${p.startsWith("+") ? ' class="add" title="새 원천이 발견되면 추가(아직 버튼 없음)"' : ""}>${esc(p)}</span>`).join("")}</div>` : "");
  const rule = (m) => (m.rule ? `<div class="mn-rule">${esc(m.rule)}</div>` : "");

  // 상세 패널 머리에 붙는 지도 정보(설명·규칙·태그·POOL·열기 링크)
  function infoHtml(m, jobId) {
    return `<div class="mapinfo"><div class="small muted">${esc(m.desc)}</div>${rule(m)}` +
      `<div class="row small" style="margin-top:6px"><span class="av av-${esc(m.avail)}">${AVAIL[m.avail]}</span>` +
      `${m.stage ? `<span class="muted">기록 단계: ${esc(m.stage)}</span>` : ""}</div>${tags(m)}${pools(m)}${linkHtml(m, jobId)}</div>`;
  }

  // 단계(stage)가 없는 노드의 간단 패널
  function simplePanel(head, body, m, ctx) {
    head.innerHTML = `<div><div class="title">${esc(m.label)}</div><div class="small muted">${esc(ctx.jobId || "전체 보기")}</div>` +
      (m.status ? `<div class="row small" style="margin-top:6px">${pill(m.status)}</div>` : "") +
      (m.summary ? `<div class="small" style="margin-top:6px">${esc(m.summary)}</div>` : "") + infoHtml(m, ctx.jobId) +
      `</div><button class="panel-close" title="닫기" data-close>×</button>`;
    body.innerHTML = `<div class="sec"><h4>이 노드</h4><p class="muted small">` +
      (m.avail === "none" ? "아직 프로그램에 없는 단계입니다. 기록이 생기면 상태가 자동으로 바뀝니다."
        : "일부 기능만 있고 job 기록과 아직 연결되지 않았습니다.") +
      `</p><p class="muted small">첨부·피드백은 기록 단계가 있는 노드에서만 붙일 수 있습니다.</p></div>`;
  }

  // ---------- 카드 ----------
  function card(m, data, o) {
    const overview = o.mode === "overview";
    const cls = ["mn", `a-${m.avail}`];
    if (m.wide) cls.push("wide");
    if (m.gate) cls.push("gate");
    if (!overview) cls.push(`s-${STATUS[m.status] || "wait"}`);
    if (!overview && data.current === m.id) cls.push("current");
    if (o.selected === m.id) cls.push("sel");
    let mid;
    if (overview) {
      const c = m.counts || {}, total = Math.max(data.total || 0, 1);
      const segs = SEGS.filter(([k]) => c[k]).map(([k, col]) => `<i style="width:${(100 * c[k]) / total}%;background:${col}" title="${k} ${c[k]}"></i>`).join("");
      const here = (m.here || []).length;
      mid = `<div class="mn-meta">${here ? `<span class="pill p-run">여기 ${here}개</span>` : ""}</div><div class="bar-mini">${segs}</div>`;
    } else {
      mid = `<div class="mn-meta">${pill(m.status)}</div><div class="mn-sum" title="${esc(m.summary)}">${esc(m.summary)}</div>`;
    }
    return `<div class="${cls.join(" ")}" data-id="${esc(m.id)}"><div class="mn-h"><b>${esc(m.label)}</b></div>` +
      `<small>${esc(m.desc)}</small>${rule(m)}${mid}${tags(m)}${pools(m)}${o.badge ? o.badge(m) : ""}</div>`;
  }

  function render(world, data, o) {
    const map = data.map, by = Object.fromEntries(map.nodes.map((n) => [n.id, n]));
    const nodes = (ids) => ids.map((id) => card(by[id], map, o)).join("");
    const zone = (z) => z.subs.length
      ? `<div class="zone make" data-zone="${esc(z.id)}"><span class="zt">${esc(z.title)}</span>${z.subs.map((s) =>
        `<div class="sub"><span class="zt">${esc(s.title)}</span><div class="nodes">${nodes(s.nodes)}</div></div>`).join("")}</div>`
      : `<div class="zone" data-zone="${esc(z.id)}"><span class="zt">${esc(z.title)}</span>` +
        `${z.note ? `<span class="zs">${esc(z.note)}</span>` : ""}<div class="nodes${z.bar ? " barrow" : ""}">${nodes(z.nodes)}</div></div>`;
    const rows = {};
    map.zones.forEach((z) => { (rows[z.row] = rows[z.row] || []).push(z); });
    world.querySelector("#mapRows").innerHTML = Object.keys(rows).sort().map((r) => `<div class="mrow">${rows[r].map(zone).join("")}</div>`).join("");
    drawWires(world, map, o);
  }

  // ---------- 연결선 ----------
  function drawWires(world, map, o) {
    const svg = world.querySelector("#wires"), W = world.getBoundingClientRect();
    if (!map) return;
    svg.setAttribute("width", world.scrollWidth); svg.setAttribute("height", world.scrollHeight);
    const st = {};
    if (o.mode !== "overview") map.nodes.forEach((n) => { st[n.id] = n.status; });
    const box = (id) => {
      const el = world.querySelector(`.mn[data-id="${id}"]`);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { l: r.left - W.left, r: r.right - W.left, t: r.top - W.top, b: r.bottom - W.top, x: (r.left + r.right) / 2 - W.left, y: (r.top + r.bottom) / 2 - W.top };
    };
    const path = (a, b) => {
      if (Math.abs(a.y - b.y) < 30) {
        const x1 = a.x < b.x ? a.r : a.l, x2 = a.x < b.x ? b.l : b.r, m = (x1 + x2) / 2;
        return `M${x1},${a.y}C${m},${a.y} ${m},${b.y} ${x2},${b.y}`;
      }
      const [y1, y2] = a.y < b.y ? [a.b, b.t] : [a.t, b.b], m = (y1 + y2) / 2;
      return `M${a.x},${y1}C${a.x},${m} ${b.x},${m} ${b.x},${y2}`;
    };
    let flowH = "", learnH = "";
    for (const e of map.edges) {
      const a = box(e.from), b = box(e.to);
      if (!a || !b) continue;
      if (e.kind === "learn") {
        learnH += `<path class="w-learn" d="${path(a, b)}" marker-end="url(#mk-learn)"/>`;
        if (e.label) {
          const x = (a.x + b.x) / 2, y = (a.y + b.y) / 2, w = e.label.length * 11 + 14;
          learnH += `<rect class="w-lbg" x="${x - w / 2}" y="${y - 11}" width="${w}" height="19" rx="5"/><text class="w-ltx" x="${x}" y="${y + 3}" text-anchor="middle">${esc(e.label)}</text>`;
        }
      } else {
        const done = st[e.from] === "완료" && st[e.to] === "완료";
        flowH += `<path class="w-flow${done ? " done" : ""}" d="${path(a, b)}" marker-end="url(#mk-${done ? "done" : "flow"})"/>`;
      }
    }
    svg.querySelector("#wireLayer").innerHTML = flowH + learnH;
  }

  function legend(el) {
    el.innerHTML = ["대기", "진행", "완료", "오류", "준비 중"].map(pill).join("") +
      `<span class="lg-sep"></span><span class="av av-have">있음</span><span class="av av-part">일부</span><span class="av av-none">준비 중(없음)</span>` +
      `<span class="lg-sep"></span><span class="mt t-tk">티키타카 핵심</span><span class="mt t-rsi">RSI 대상</span><span class="mt t-user">사용자 결정</span>` +
      `<span class="lg-sep"></span><span class="lg-line"><svg width="28" height="8"><path d="M0 4H28" stroke="#6b7280" stroke-width="2"/></svg>작업 순서</span>` +
      `<span class="lg-line"><svg width="28" height="8"><path d="M0 4H28" stroke="#a78bfa" stroke-width="2" stroke-dasharray="5 4"/></svg>배운 것이 돌아가는 길</span>`;
  }

  window.FlowMap = { render, drawWires, legend, infoHtml, simplePanel, link };
})();
