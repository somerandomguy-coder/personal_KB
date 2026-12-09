"""The concept-map page of the dashboard: a self-contained HTML page (no CDN, works offline)."""

CONCEPT_MAP_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Concept map | PKB</title>
<style>
  :root {
    --bg: #1e1e2e; --surface: #181825; --card: #252538; --line: #313244;
    --text: #cdd6f4; --muted: #a6adc8; --accent: #89b4fa;
    --l0: #6c7086; --l1: #9399b2; --l2: #89b4fa; --l3: #a6e3a1; --l4: #f9e2af; --l5: #fab387;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; background: var(--bg);
         color: var(--text); display: grid; grid-template-columns: 320px 1fr; height: 100vh; overflow: hidden; }
  aside { background: var(--surface); border-right: 1px solid var(--line); padding: 16px; overflow-y: auto;
          display: flex; flex-direction: column; gap: 14px; }
  h1 { font-size: 1.05rem; margin: 0; }
  h2 { font-size: 0.75rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 0 0 6px; }
  a { color: var(--accent); }
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .stat { background: var(--card); border-radius: 8px; padding: 8px; text-align: center; }
  .stat b { display: block; font-size: 1.2rem; }
  .stat span { font-size: .7rem; color: var(--muted); }
  .legend { display: flex; flex-direction: column; gap: 3px; font-size: .8rem; }
  .legend div { display: flex; align-items: center; gap: 8px; cursor: pointer; }
  .legend div.off { opacity: .35; }
  .dot { width: 12px; height: 12px; border-radius: 50%; flex: none; }
  .count { margin-left: auto; color: var(--muted); }
  input, select { width: 100%; background: var(--card); color: var(--text); border: 1px solid var(--line);
                  border-radius: 6px; padding: 7px 8px; font: inherit; }
  label.check { display: flex; gap: 8px; align-items: center; font-size: .85rem; }
  label.check input { width: auto; }
  #details { background: var(--card); border-radius: 8px; padding: 10px; font-size: .85rem; line-height: 1.5; }
  #details .title { font-weight: 600; font-size: .95rem; }
  .keys { font-size: .75rem; color: var(--muted); line-height: 1.6; }
  .keys svg { vertical-align: middle; }
  main { position: relative; }
  svg#map { width: 100%; height: 100%; display: block; cursor: grab; }
  .edge { fill: none; }
  .edge.requires { stroke: #7f849c; stroke-width: 1.4; }
  .edge.area { stroke: #45475a; stroke-width: 1; }
  .edge.related { stroke: #74c7ec; stroke-width: 1; stroke-dasharray: 2 4; }
  .edge.contrasts { stroke: #f38ba8; stroke-width: 1; stroke-dasharray: 6 4; }
  .node circle { stroke: var(--bg); stroke-width: 1.5; cursor: pointer; }
  .node.frontier circle { stroke: #f5e0dc; stroke-width: 2; stroke-dasharray: 3 2; }
  .node.goal circle { stroke: #f9e2af; stroke-width: 3; }
  .node.external circle { stroke: #a6adc8; stroke-width: 1.5; stroke-dasharray: 2 2; }
  .node.external text { font-style: italic; }
  .node text { font-size: 11px; fill: var(--text); pointer-events: none; paint-order: stroke;
               stroke: var(--bg); stroke-width: 3px; }
  .node.dim, .edge.dim { opacity: .12; }
  .node.selected circle { stroke: #fff; stroke-width: 3; }
  #timebar { position: absolute; left: 16px; right: 16px; bottom: 14px; background: rgba(24,24,37,.92);
             border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; }
  #timebar input { padding: 0; }
  #timelabel { font-size: .8rem; color: var(--muted); margin-top: 4px; white-space: nowrap; overflow: hidden;
               text-overflow: ellipsis; }
  #empty { position: absolute; inset: 0; display: none; align-items: center; justify-content: center;
           color: var(--muted); text-align: center; padding: 40px; }
</style>
</head>
<body>
<aside>
  <div>
    <h1>Concept map</h1>
    <div class="keys">{{VAULT_NAME}} · <a href="/flashcards">flashcards</a></div>
  </div>
  <div class="stats">
    <div class="stat"><b id="s-total">–</b><span>concepts</span></div>
    <div class="stat"><b id="s-due">–</b><span>due today</span></div>
    <div class="stat"><b id="s-ready">–</b><span>ready to learn</span></div>
    <div class="stat"><b id="s-verified">–</b><span>verified</span></div>
    <div class="stat"><b id="s-rusty">–</b><span>rusty</span></div>
    <div class="stat"><b id="s-streak">–</b><span>day streak</span></div>
  </div>
  <div>
    <h2>Level (click to hide)</h2>
    <div class="legend" id="legend"></div>
  </div>
  <div>
    <h2>Area</h2>
    <select id="area"><option value="">Everything</option></select>
  </div>
  <div>
    <h2>Search <button id="fit" style="float:right;font-size:.7rem;background:var(--card);color:var(--text);border:1px solid var(--line);border-radius:5px;cursor:pointer">Fit view</button></h2>
    <input id="search" placeholder="Title…" autocomplete="off">
  </div>
  <div>
    <label class="check"><input type="checkbox" id="show-parked"> Show parked</label>
    <label class="check"><input type="checkbox" id="show-area-edges" checked> Show area links</label>
  </div>
  <div id="details">Click a concept to see it here.</div>
  <div class="keys">
    <h2>Key</h2>
    Faded = rusty (low retention) · dashed outline = ready to learn · gold outline = goal<br>
    <svg width="34" height="8"><line x1="0" y1="4" x2="34" y2="4" class="edge requires"/></svg> requires
    <svg width="34" height="8"><line x1="0" y1="4" x2="34" y2="4" class="edge related"/></svg> related
    <svg width="34" height="8"><line x1="0" y1="4" x2="34" y2="4" class="edge contrasts"/></svg> contrasts
    <svg width="34" height="8"><line x1="0" y1="4" x2="34" y2="4" class="edge area"/></svg> area
  </div>
</aside>
<main>
  <svg id="map">
    <defs>
      <marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="#7f849c"/>
      </marker>
    </defs>
    <g id="viewport"><g id="edges"></g><g id="nodes"></g></g>
  </svg>
  <div id="empty">No concepts yet. Ask your agent to "map out" an area you're learning,<br>or run <code>pkb import-roadmap</code>.</div>
  <div id="timebar">
    <input type="range" id="time" min="0" max="0" value="0">
    <div id="timelabel">Now</div>
  </div>
</main>
<script>
const LEVEL_NAMES = ["unknown", "heard of", "remember", "use", "know why", "deep"];
const COLORS = [0,1,2,3,4,5].map(i => getComputedStyle(document.documentElement).getPropertyValue('--l' + i).trim());
const VAULT_NAME = {{VAULT_NAME_JSON}};
const NS = "http://www.w3.org/2000/svg";
const svg = document.getElementById('map'), viewport = document.getElementById('viewport');
let data = null, timeline = [], pos = {}, selected = null;
let hiddenLevels = new Set(), view = { x: 0, y: 0, k: 1 };

function el(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

// -- layout: a small force simulation, positions kept between loads ---------
function layout(nodes, edges, iterations) {
  const w = svg.clientWidth || 900, h = svg.clientHeight || 700;
  const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
  nodes.forEach((n, i) => {
    if (!pos[n.id]) {
      const nb = edges.find(e => (e.source === n.id && pos[e.target]) || (e.target === n.id && pos[e.source]));
      const anchor = nb ? pos[nb.source === n.id ? nb.target : nb.source] : null;
      const a = i * 2.4;
      pos[n.id] = anchor ? { x: anchor.x + 30 * Math.cos(a), y: anchor.y + 30 * Math.sin(a) }
                         : { x: w / 2 + 200 * Math.cos(a) * Math.sqrt(i / (nodes.length + 1)),
                             y: h / 2 + 200 * Math.sin(a) * Math.sqrt(i / (nodes.length + 1)) };
    }
  });
  const links = edges.filter(e => byId[e.source] && byId[e.target]);
  for (let it = 0; it < iterations; it++) {
    const alpha = 1 - it / iterations, disp = {};
    nodes.forEach(n => disp[n.id] = { x: 0, y: 0 });
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = pos[nodes[i].id], b = pos[nodes[j].id];
        let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy || 0.01;
        if (d2 > 250000) continue;
        const f = 1800 / d2;
        disp[nodes[i].id].x += dx * f; disp[nodes[i].id].y += dy * f;
        disp[nodes[j].id].x -= dx * f; disp[nodes[j].id].y -= dy * f;
      }
    }
    links.forEach(e => {
      const a = pos[e.source], b = pos[e.target];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      const target = e.relation === 'area' ? 110 : 80, k = e.relation === 'area' ? 0.02 : 0.05;
      const f = (d - target) * k;
      disp[e.source].x += dx / d * f; disp[e.source].y += dy / d * f;
      disp[e.target].x -= dx / d * f; disp[e.target].y -= dy / d * f;
    });
    nodes.forEach(n => {
      const p = pos[n.id], v = disp[n.id];
      v.x += (w / 2 - p.x) * 0.002; v.y += (h / 2 - p.y) * 0.002;
      const len = Math.sqrt(v.x * v.x + v.y * v.y), cap = 12 * alpha + 0.5;
      if (len > cap) { v.x *= cap / len; v.y *= cap / len; }
      p.x += v.x; p.y += v.y;
    });
  }
}

// -- filters ----------------------------------------------------------------
function descendantsOf(areaId) {
  const out = new Set([areaId]);
  let grew = true;
  while (grew) {
    grew = false;
    data.edges.forEach(e => { if (e.relation === 'area' && out.has(e.target) && !out.has(e.source)) { out.add(e.source); grew = true; } });
  }
  // and what those require, so the prerequisites show
  data.edges.forEach(e => { if (e.relation === 'requires' && out.has(e.source)) out.add(e.target); });
  return out;
}

function visibleNodes() {
  const area = document.getElementById('area').value;
  const inArea = area ? descendantsOf(area) : null;
  const parked = document.getElementById('show-parked').checked;
  return data.nodes.filter(n => !hiddenLevels.has(n.level) && (parked || !n.parked) && (!inArea || inArea.has(n.id)));
}

// -- drawing ----------------------------------------------------------------
function radius(n) { return 6 + n.level * 1.6; }

function draw() {
  const nodes = visibleNodes(), ids = new Set(nodes.map(n => n.id));
  const showArea = document.getElementById('show-area-edges').checked;
  const edges = data.edges.filter(e => ids.has(e.source) && ids.has(e.target) && (showArea || e.relation !== 'area'));
  const q = document.getElementById('search').value.trim().toLowerCase();
  const match = n => !q || n.title.toLowerCase().includes(q);
  const eg = document.getElementById('edges'), ng = document.getElementById('nodes');
  eg.replaceChildren(); ng.replaceChildren();
  document.getElementById('empty').style.display = data.nodes.length ? 'none' : 'flex';
  const byId = Object.fromEntries(nodes.map(n => [n.id, n]));

  edges.forEach(e => {
    const a = pos[e.source], b = pos[e.target];
    const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1, r = radius(byId[e.target]) + 2;
    const line = el('line', { x1: a.x, y1: a.y, x2: b.x - dx / d * r, y2: b.y - dy / d * r,
                              class: `edge ${e.relation}` + (q && !(match(byId[e.source]) || match(byId[e.target])) ? ' dim' : '') }, eg);
    if (e.relation === 'requires') line.setAttribute('marker-end', 'url(#arrow)');
  });

  nodes.forEach(n => {
    const p = pos[n.id];
    const g = el('g', { class: 'node' + (n.frontier ? ' frontier' : '') + (n.goal ? ' goal' : '') + (n.external ? ' external' : '')
                        + (q && !match(n) ? ' dim' : '') + (selected === n.id ? ' selected' : ''),
                        transform: `translate(${p.x},${p.y})` }, ng);
    const opacity = n.retention == null ? 0.9 : 0.25 + 0.75 * n.retention;
    el('circle', { r: radius(n), fill: COLORS[n.level], 'fill-opacity': n.parked ? 0.2 : opacity }, g);
    const t = el('text', { x: radius(n) + 4, y: 4 }, g);
    t.textContent = n.title;
    g.addEventListener('mousedown', ev => startDrag(ev, n.id));
    g.addEventListener('click', ev => { ev.stopPropagation(); select(n.id); });
  });
  applyView();
}

function select(id) {
  selected = id;
  const n = data.nodes.find(x => x.id === id), box = document.getElementById('details');
  box.replaceChildren();
  if (!n) { box.textContent = 'Click a concept to see it here.'; draw(); return; }
  const line = (label, value) => { const d = document.createElement('div'); d.textContent = `${label}: ${value}`; box.appendChild(d); };
  const t = document.createElement('div'); t.className = 'title'; t.textContent = n.title; box.appendChild(t);
  line('Level', `${n.level} · ${n.level_name} (${n.level_source})`);
  if (n.retention != null) line('Retention', `${Math.round(n.retention * 100)}%` + (n.due ? `, next review ${n.due.slice(0, 10)}` : ''));
  if (n.frontier) line('Ready to learn', 'its prerequisites are known');
  if (n.goal) line('Goal', 'yes');
  if (n.parked) line('Status', 'parked');
  if (n.external) line('Origin', 'outside material, not learned yet' );
  const titles = Object.fromEntries(data.nodes.map(x => [x.id, x.title]));
  const rel = (r, dir) => data.edges.filter(e => e.relation === r && (dir ? e.source === id : e.target === id)).map(e => titles[dir ? e.target : e.source]);
  if (rel('requires', true).length) line('Requires', rel('requires', true).join(', '));
  if (rel('requires', false).length) line('Needed by', rel('requires', false).join(', '));
  if (n.areas.length) line('Area', n.areas.map(a => titles[a] || a).join(', '));
  if (!n.has_explanation) line('Your note', 'not written yet');
  const a = document.createElement('a');
  a.href = `obsidian://open?vault=${encodeURIComponent(VAULT_NAME)}&file=${encodeURIComponent(n.path)}`;
  a.textContent = 'Open in Obsidian';
  box.appendChild(a);
  draw();
}

// -- pan, zoom, drag ----------------------------------------------------------
function applyView() { viewport.setAttribute('transform', `translate(${view.x},${view.y}) scale(${view.k})`); }
function fit() {
  const nodes = visibleNodes();
  if (!nodes.length) return;
  const xs = nodes.map(n => pos[n.id].x), ys = nodes.map(n => pos[n.id].y);
  const minX = Math.min(...xs) - 40, maxX = Math.max(...xs) + 140, minY = Math.min(...ys) - 40, maxY = Math.max(...ys) + 40;
  const w = svg.clientWidth, h = svg.clientHeight - 80;  // leave room for the time bar
  view.k = Math.min(2, Math.max(0.2, Math.min(w / (maxX - minX), h / (maxY - minY))));
  view.x = (w - (maxX - minX) * view.k) / 2 - minX * view.k;
  view.y = (h - (maxY - minY) * view.k) / 2 - minY * view.k;
  applyView();
}
svg.addEventListener('wheel', ev => {
  ev.preventDefault();
  const k = Math.min(4, Math.max(0.2, view.k * (ev.deltaY < 0 ? 1.12 : 1 / 1.12)));
  const r = svg.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
  view.x = mx - (mx - view.x) * k / view.k; view.y = my - (my - view.y) * k / view.k; view.k = k;
  applyView();
}, { passive: false });
let drag = null;
svg.addEventListener('mousedown', ev => { if (!drag) drag = { pan: true, x: ev.clientX, y: ev.clientY }; });
function startDrag(ev, id) { ev.stopPropagation(); drag = { id, x: ev.clientX, y: ev.clientY }; }
window.addEventListener('mousemove', ev => {
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
  drag.x = ev.clientX; drag.y = ev.clientY;
  if (drag.pan) { view.x += dx; view.y += dy; applyView(); }
  else { pos[drag.id].x += dx / view.k; pos[drag.id].y += dy / view.k; drag.moved = true; draw(); }
});
window.addEventListener('mouseup', () => { drag = null; });
svg.addEventListener('click', () => select(null));

// -- sidebar ------------------------------------------------------------------
function fillSidebar() {
  const s = data.summary;
  const set = (id, v) => document.getElementById(id).textContent = v == null ? '–' : v;
  set('s-total', s.total); set('s-due', s.due_today); set('s-ready', s.ready_to_learn); set('s-streak', s.streak_days);
  set('s-verified', data.nodes.filter(n => n.level_source === 'verified' && n.level > 0).length);
  set('s-rusty', data.at ? null : data.nodes.filter(n => n.retention != null && n.retention < 0.7).length);
  const legend = document.getElementById('legend');
  legend.replaceChildren();
  LEVEL_NAMES.forEach((name, i) => {
    const row = document.createElement('div');
    if (hiddenLevels.has(i)) row.className = 'off';
    const dot = document.createElement('span'); dot.className = 'dot'; dot.style.background = COLORS[i];
    const label = document.createElement('span'); label.textContent = `${i} · ${name}`;
    const count = document.createElement('span'); count.className = 'count'; count.textContent = s.by_level[name];
    row.append(dot, label, count);
    row.addEventListener('click', () => { hiddenLevels.has(i) ? hiddenLevels.delete(i) : hiddenLevels.add(i); fillSidebar(); draw(); });
    legend.appendChild(row);
  });
  const sel = document.getElementById('area'), current = sel.value;
  sel.replaceChildren(new Option('Everything', ''));
  data.areas.forEach(a => sel.appendChild(new Option(a.title, a.id)));
  sel.value = data.areas.some(a => a.id === current) ? current : '';
}

async function load(at) {
  const url = at ? `/api/concept-map?at=${encodeURIComponent(at)}` : '/api/concept-map';
  data = await (await fetch(url)).json();
  const first = !Object.keys(pos).length;
  layout(data.nodes, data.edges, first ? 400 : 120);
  fillSidebar();
  if (selected && !data.nodes.some(n => n.id === selected)) selected = null;
  select(selected);  // refreshes the details panel for this point in time, then draws
  if (first) fit();
}

async function init() {
  timeline = await (await fetch('/api/timeline')).json();
  const slider = document.getElementById('time');
  slider.max = timeline.length; slider.value = timeline.length;
  let pending = null;
  slider.addEventListener('input', () => {
    const i = Number(slider.value), label = document.getElementById('timelabel');
    if (i >= timeline.length) label.textContent = 'Now';
    else label.textContent = `${timeline[i].date.slice(0, 10)} · ${timeline[i].subject} · ${timeline[i].actor}`;
    clearTimeout(pending);
    pending = setTimeout(() => load(i >= timeline.length ? null : timeline[i].commit), 150);
  });
  if (!timeline.length) document.getElementById('timelabel').textContent = 'Now (no git history yet)';
  ['show-parked', 'show-area-edges'].forEach(id => document.getElementById(id).addEventListener('change', draw));
  document.getElementById('area').addEventListener('change', () => { draw(); fit(); });
  document.getElementById('fit').addEventListener('click', fit);
  window.addEventListener('resize', fit);
  document.getElementById('search').addEventListener('input', draw);
  await load(null);
}
init();
</script>
</body>
</html>
"""
