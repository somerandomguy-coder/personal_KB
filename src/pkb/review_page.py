"""The phone review page served at /review: one card, think, reveal, grade."""

REVIEW_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f7f5f0" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#16161a" media="(prefers-color-scheme: dark)">
<title>Review · {{VAULT_NAME}}</title>
<style>
  :root {
    --bg: #f7f5f0; --card: #ffffff; --text: #1f1f24; --muted: #6b6b76; --line: #e4e1d9;
    --accent: #3d5a80; --again: #c0392b; --hard: #b9770e; --good: #2e7d32; --easy: #1565c0;
    --chip: #eef1f6;
  }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #16161a; --card: #212127; --text: #ececf1; --muted: #9a9aa6; --line: #33333b;
            --accent: #8fb3e0; --chip: #2a2f3a; }
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; }
  body { background: var(--bg); color: var(--text); font: 17px/1.5 system-ui, -apple-system, "Segoe UI",
         "PingFang SC", "Microsoft YaHei", sans-serif; display: flex; flex-direction: column;
         padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom); }
  header { display: flex; justify-content: space-between; align-items: center; padding: 12px 18px;
           color: var(--muted); font-size: 14px; }
  .bar { height: 3px; background: var(--line); margin: 0 18px; border-radius: 2px; overflow: hidden; }
  .bar > div { height: 100%; background: var(--accent); width: 0; transition: width .3s; }
  main { flex: 1; display: flex; flex-direction: column; padding: 16px 18px; gap: 14px; overflow-y: auto; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 22px 20px;
          min-height: 40vh; display: flex; flex-direction: column; gap: 16px; }
  .meta { display: flex; gap: 8px; align-items: center; font-size: 12px; color: var(--muted);
          text-transform: uppercase; letter-spacing: .06em; }
  .meta .why { text-transform: none; letter-spacing: 0; margin-left: auto; }
  .front { font-size: 21px; line-height: 1.45; }
  .front.zh { font-size: 24px; }
  .back { border-top: 1px dashed var(--line); padding-top: 16px; white-space: pre-wrap; }
  .back strong, .front strong { color: var(--accent); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { background: var(--chip); border-radius: 999px; padding: 3px 10px; font-size: 13px; color: var(--muted); }
  .hint { color: var(--muted); font-size: 14px; text-align: center; }
  footer { padding: 12px 18px 18px; }
  button { font: inherit; border: 0; border-radius: 12px; padding: 16px 8px; cursor: pointer; width: 100%;
           -webkit-tap-highlight-color: transparent; }
  #reveal { background: var(--accent); color: var(--bg); font-weight: 600; }
  .grades { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .grades button { color: #fff; font-weight: 600; font-size: 15px; }
  .grades small { display: block; font-weight: 400; opacity: .85; font-size: 11px; }
  .g-again { background: var(--again); } .g-hard { background: var(--hard); }
  .g-good { background: var(--good); } .g-easy { background: var(--easy); }
  .done { text-align: center; margin: auto; color: var(--muted); }
  .done h2 { color: var(--text); margin-bottom: 4px; }
  .err { color: var(--again); text-align: center; font-size: 14px; }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<header><span>{{VAULT_NAME}}</span><span id="count"></span></header>
<div class="bar"><div id="progress"></div></div>
<main id="main"><p class="hint">Loading today's cards…</p></main>
<footer>
  <button id="reveal" hidden>Show answer</button>
  <div class="grades" id="grades" hidden>
    <button class="g-again" data-g="again">Again<small>forgot</small></button>
    <button class="g-hard" data-g="hard">Hard<small>struggled</small></button>
    <button class="g-good" data-g="good">Good<small>got it</small></button>
    <button class="g-easy" data-g="easy">Easy<small>instant</small></button>
  </div>
  <p class="err" id="err" hidden></p>
</footer>
<script>
const LABELS = { explain: "Explain", prerequisites: "Builds on", contrast: "Contrast", past_probe: "Past question",
                 cloze: "Fill the gap", meaning: "Meaning", produce: "Produce" };
let cards = [], i = 0, done = 0, busy = false;
const $ = id => document.getElementById(id);

function esc(s) { return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
function md(s) { return esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"); }
const isZh = s => /[㐀-鿿]/.test(s);

function show() {
  $("err").hidden = true;
  $("count").textContent = cards.length ? `${Math.min(i + 1, cards.length)} / ${cards.length}` : "";
  $("progress").style.width = cards.length ? `${100 * done / cards.length}%` : "0";
  if (i >= cards.length) {
    $("main").innerHTML = `<div class="done"><h2>${cards.length ? "All done" : "Nothing to review"}</h2>
      <p>${cards.length ? `${done} cards reviewed. They come back when they're due.` :
        "No cards are due. Write an explanation in a concept note, or collect some Chinese, and cards appear here."}</p></div>`;
    $("reveal").hidden = true; $("grades").hidden = true;
    return;
  }
  const c = cards[i];
  const chips = (c.neighbours || []).map(n => `<span class="chip">${esc(n)}</span>`).join("");
  $("main").innerHTML = `<div class="card">
      <div class="meta"><span>${esc(LABELS[c.type] || c.type)}</span><span>· ${esc(c.subject)}</span>
        <span class="why">${esc(c.reason || "")}</span></div>
      <div class="front ${isZh(c.front) ? "zh" : ""}">${md(c.front)}</div>
      <div class="back" id="back" hidden>${md(c.back)}</div>
      ${chips ? `<div class="chips">${chips}</div>` : ""}
    </div>
    <p class="hint" id="think">Answer in your head, or out loud, before you look.</p>`;
  $("reveal").hidden = false; $("grades").hidden = true;
}

function reveal() {
  if (i >= cards.length) return;
  $("back").hidden = false; $("think").hidden = true;
  $("reveal").hidden = true; $("grades").hidden = false;
}

async function grade(g) {
  if (busy || i >= cards.length) return;
  busy = true;
  const c = cards[i];
  try {
    const r = await fetch("api/review", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: c.kind, key: c.key, type: c.type, front: c.front, grade: g }) });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    done++; i++; show();
  } catch (e) {
    $("err").textContent = "Couldn't save that grade: " + e.message; $("err").hidden = false;
  } finally { busy = false; }
}

$("reveal").onclick = reveal;
document.querySelectorAll("#grades button").forEach(b => b.onclick = () => grade(b.dataset.g));
document.addEventListener("keydown", e => {
  if (e.key === " " || e.key === "Enter") { e.preventDefault(); reveal(); }
  const g = { "1": "again", "2": "hard", "3": "good", "4": "easy" }[e.key];
  if (g && !$("grades").hidden) grade(g);
});

fetch("api/deck").then(r => r.json()).then(d => { cards = d.cards || []; show(); })
  .catch(e => { $("main").innerHTML = `<p class="err">Couldn't load cards: ${esc(e.message)}</p>`; });
</script>
</body>
</html>
"""
