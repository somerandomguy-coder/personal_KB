"""Local Web Dashboard for the AI-Native Personal Knowledge Base.

The home page is the learner's concept map (levels, retention, what's ready to learn,
and a time slider over the vault's git history). /flashcards holds the approval
workflow for staged flashcards and the experimental HippoRAG graph.
"""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
import sqlite3
import time
from typing import Any, Optional
import urllib.error
import urllib.parse
import urllib.request

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from pkb import cards as review_cards
from pkb.concept_view import concept_map_data, timeline
from pkb.concepts import ConceptGraph
from pkb.config import PKBConfig
from pkb.dashboard_map import CONCEPT_MAP_HTML
from pkb.history import History
from pkb.review_page import REVIEW_HTML
from pkb.sync_ledger import SyncLedger


def create_dashboard_app(vault_path: Path | str | None = None) -> FastAPI:
    """Create and configure the FastAPI web dashboard application.

    Args:
        vault_path: Path to the root Obsidian vault directory.

    Returns:
        Configured FastAPI application instance.
    """
    if vault_path is not None:
        vault_dir = Path(vault_path).resolve()
        config = PKBConfig(vault_path=vault_dir)
    else:
        config = PKBConfig()
        vault_dir = config.vault_path.resolve()

    internal_dir = (config.internal_dir or (vault_dir / ".pkb")).resolve()
    internal_dir.mkdir(parents=True, exist_ok=True)
    projections_dir = internal_dir / "projections"
    projections_dir.mkdir(parents=True, exist_ok=True)

    history = History(vault_dir)

    app = FastAPI(
        title="AI-Native Personal Knowledge Base Dashboard",
        description="Local web dashboard for HippoRAG graph visualization and Anki flashcard review",
        version="0.1.0",
    )

    def _get_ledger() -> SyncLedger:
        ledger_path = internal_dir / "sync_ledger.db"
        return SyncLedger(ledger_path)

    def _get_staging_file() -> Path:
        return internal_dir / "staged_flashcards.json"

    # Optional FastMCP mount for SSE transport
    try:
        from pkb.mcp_server import create_pkb_mcp_server

        is_mock = os.environ.get("PKB_MOCK_PROJECTIONS") == "1"
        mcp_server = create_pkb_mcp_server(
            vault_path=vault_dir,
            mock_projections=is_mock,
        )
        app.mount("/sse", mcp_server.http_app())
    except Exception:
        pass

    # ==========================================================================
    # API Endpoints
    # ==========================================================================

    @app.get("/api/status")
    def get_status() -> dict[str, Any]:
        """Return ledger stats, projection status, and vault path."""
        ledger = _get_ledger()
        stats = ledger.get_stats()

        # Projection status summary
        proj_counts: dict[str, int] = {}
        with ledger._connect() as conn:
            cursor = conn.execute(
                "SELECT projection_name, COUNT(*) FROM projection_status GROUP BY projection_name"
            )
            for row in cursor.fetchall():
                proj_counts[row[0]] = row[1]

        return {
            "vault_path": str(vault_dir),
            "total_documents": stats["total_documents"],
            "synced_documents": stats["synced_documents"],
            "pending_documents": stats["pending_documents"],
            "domains": stats["domains"],
            "projection_status": proj_counts,
            "ledger_stats": stats,
        }

    @app.get("/api/graph")
    def get_graph() -> dict[str, Any]:
        """Return Cytoscape and D3 compatible graph JSON from HippoRAG projection."""
        hippo_json = projections_dir / "hipporag.json"
        hippo_db = projections_dir / "hipporag.db"

        nodes_dict: dict[str, dict[str, Any]] = {}
        edges_list: list[dict[str, Any]] = []

        if hippo_json.exists():
            try:
                data = json.loads(hippo_json.read_text(encoding="utf-8"))
                nodes_dict = data.get("nodes", {})
                edges_list = data.get("edges", [])
            except Exception:
                pass
        elif hippo_db.exists():
            try:
                conn = sqlite3.connect(str(hippo_db))
                conn.row_factory = sqlite3.Row
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT id, type, name, title, domain, snippet FROM hipporag_nodes")
                    for row in cur.fetchall():
                        nodes_dict[row["id"]] = dict(row)
                    cur.execute("SELECT source, target, relation, weight FROM hipporag_edges")
                    for row in cur.fetchall():
                        edges_list.append(dict(row))
                finally:
                    conn.close()
            except Exception:
                pass

        # Build D3-compatible nodes and links
        d3_nodes = []
        for n_id, n_data in nodes_dict.items():
            d3_nodes.append({
                "id": n_id,
                "label": n_data.get("name") or n_data.get("title") or n_id,
                "name": n_data.get("name") or n_data.get("title") or n_id,
                "type": n_data.get("type", "phrase"),
                "domain": n_data.get("domain", ""),
                "title": n_data.get("title", ""),
                "snippet": n_data.get("snippet", ""),
            })

        d3_edges = []
        for e in edges_list:
            d3_edges.append({
                "source": e["source"],
                "target": e["target"],
                "relation": e.get("relation", "relates_to"),
                "weight": float(e.get("weight", 1.0)),
            })

        # Build Cytoscape-compatible elements
        cy_nodes = [
            {
                "data": {
                    "id": n["id"],
                    "label": n["label"],
                    "type": n["type"],
                    "domain": n["domain"],
                    "title": n["title"],
                }
            }
            for n in d3_nodes
        ]
        cy_edges = [
            {
                "data": {
                    "id": f"{e['source']}--{e['relation']}->{e['target']}",
                    "source": e["source"],
                    "target": e["target"],
                    "relation": e["relation"],
                    "weight": e["weight"],
                }
            }
            for e in d3_edges
        ]

        return {
            "nodes": d3_nodes,
            "edges": d3_edges,
            "links": d3_edges,
            "elements": {
                "nodes": cy_nodes,
                "edges": cy_edges,
            },
        }

    @app.get("/api/flashcards")
    def get_flashcards() -> list[dict[str, Any]]:
        """Return list of staged flashcards from .pkb/staged_flashcards.json."""
        staging_file = _get_staging_file()
        if not staging_file.exists():
            return []
        try:
            return json.loads(staging_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    @app.post("/api/flashcards/{card_id}/approve")
    def approve_flashcard(card_id: str) -> dict[str, Any]:
        """Mark flashcard as approved and push to AnkiConnect if available."""
        staging_file = _get_staging_file()
        if not staging_file.exists():
            raise HTTPException(status_code=404, detail=f"Flashcard '{card_id}' not found")

        try:
            cards = json.loads(staging_file.read_text(encoding="utf-8"))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to read flashcard store: {e}")

        target_card: Optional[dict[str, Any]] = None
        for c in cards:
            if c.get("id") == card_id:
                target_card = c
                break

        if target_card is None:
            raise HTTPException(status_code=404, detail=f"Flashcard '{card_id}' not found")

        target_card["status"] = "approved"
        target_card["approved_at"] = time.time()

        # Optional AnkiConnect sync attempt
        pushed_to_anki = False
        anki_url = config.ankiconnect_url
        anki_payload = {
            "action": "addNote",
            "version": 6,
            "params": {
                "note": {
                    "deckName": "PKB-Review",
                    "modelName": "Basic",
                    "fields": {
                        "Front": target_card.get("front", ""),
                        "Back": target_card.get("back", ""),
                    },
                    "tags": ["pkb", target_card.get("card_type", "concept")],
                }
            },
        }
        try:
            req = urllib.request.Request(
                anki_url,
                data=json.dumps(anki_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=0.5) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                if not result.get("error"):
                    pushed_to_anki = True
        except Exception:
            pushed_to_anki = False

        staging_file.write_text(
            json.dumps(cards, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        return {
            "status": "approved",
            "card_id": card_id,
            "card": target_card,
            "pushed_to_anki": pushed_to_anki,
        }

    # ==========================================================================
    # Web UI Single Page
    # ==========================================================================

    @app.get("/api/concept-map")
    def get_concept_map(at: Optional[str] = None) -> dict[str, Any]:
        """The learner's concept map now, or at a commit of the vault's history."""
        if at is not None and not re.fullmatch(r"[0-9a-f]{7,40}", at):
            raise HTTPException(status_code=400, detail="at must be a commit id")
        return concept_map_data(vault_dir, history, at)

    @app.get("/api/timeline")
    def get_timeline() -> list[dict[str, Any]]:
        """Commits that changed concepts, oldest first (stops for the time slider)."""
        return timeline(history)

    @app.get("/", response_class=HTMLResponse)
    def index_view() -> str:
        """The concept map."""
        return (CONCEPT_MAP_HTML.replace("{{VAULT_NAME_JSON}}", json.dumps(vault_dir.name))
                .replace("{{VAULT_NAME}}", html.escape(vault_dir.name)))

    # -- phone review ------------------------------------------------------------

    @app.get("/review", response_class=HTMLResponse)
    def review_view() -> str:
        """One card at a time: think, reveal, grade. Made for a phone."""
        return REVIEW_HTML.replace("{{VAULT_NAME}}", html.escape(vault_dir.name))

    @app.get("/api/deck")
    def get_deck() -> dict[str, Any]:
        """Today's cards: concepts due, never reviewed, then Chinese."""
        return review_cards.deck(vault_dir)

    @app.get("/api/cards")
    def get_cards() -> dict[str, Any]:
        """Every card the vault can make, with schedules (for an offline app)."""
        return review_cards.export(vault_dir)

    @app.post("/api/review")
    async def post_review(request: Request) -> dict[str, Any]:
        """Record a self-grade. Schedules the next review; never changes a level."""
        origin = request.headers.get("origin")
        if origin and urllib.parse.urlsplit(origin).netloc != request.headers.get("host", ""):
            raise HTTPException(status_code=403, detail="Grades can only come from this page.")
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(status_code=415, detail="Send JSON.")
        try:
            body = await request.json()
            kind, key, ctype = str(body["kind"]), str(body["key"]), str(body["type"])
            front, grade = str(body.get("front", ""))[:500], str(body["grade"])
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail="Expected kind, key, type, front, grade.") from exc
        history.begin()
        try:
            result = review_cards.record_self_grade(vault_dir, kind, key, ctype, front, grade)
        except (ValueError, LookupError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        subject = key if kind == "language" else ConceptGraph.load(vault_dir).get(key).id
        history.commit("review.self", f"self-review {key}: {grade}", f"{ctype}: {front}"[:200],
                       [subject] if kind == "concept" else [],
                       extra=[("Pkb-Item", key)] if kind == "language" else [])
        return result

    @app.get("/flashcards", response_class=HTMLResponse)
    def flashcards_view() -> str:
        """Staged flashcards (and the experimental HippoRAG graph)."""
        return DASHBOARD_HTML_TEMPLATE.replace("{{VAULT_PATH}}", str(vault_dir))

    return app


DASHBOARD_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>PKB Dashboard | Personal Knowledge Base</title>
  <style>
    :root {
      --bg: #1e1e2e;
      --surface: #181825;
      --card: #252538;
      --text: #cdd6f4;
      --text-muted: #a6adc8;
      --accent: #89b4fa;
      --accent-alt: #cba6f7;
      --success: #a6e3a1;
      --warning: #f9e2af;
      --danger: #f38ba8;
      --border: #313244;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background-color: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      line-height: 1.5;
      padding: 24px;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-bottom: 20px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 24px;
    }
    h1 { font-size: 1.6rem; color: var(--accent); }
    .badge {
      display: inline-block;
      padding: 4px 10px;
      font-size: 0.75rem;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text-muted);
    }
    .badge-success { background: rgba(166, 227, 161, 0.15); color: var(--success); border-color: var(--success); }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
    }
    .card-title {
      font-size: 0.85rem;
      color: var(--text-muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-bottom: 8px;
    }
    .card-metric {
      font-size: 1.8rem;
      font-weight: 700;
      color: var(--text);
    }
    .section-title {
      font-size: 1.2rem;
      color: var(--accent-alt);
      margin-bottom: 12px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .split-view {
      display: grid;
      grid-template-columns: 2fr 1fr;
      gap: 20px;
      margin-bottom: 24px;
    }
    @media (max-width: 900px) {
      .split-view { grid-template-columns: 1fr; }
    }
    #graph-container {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      height: 480px;
      position: relative;
      overflow: hidden;
    }
    svg.graph-svg {
      width: 100%;
      height: 100%;
    }
    .node-passage { fill: #89b4fa; stroke: #b4befe; stroke-width: 2; }
    .node-phrase { fill: #cba6f7; stroke: #f5c2e7; stroke-width: 1.5; }
    .edge-link { stroke: #45475a; stroke-width: 1.5; stroke-opacity: 0.8; }
    .node-label { fill: var(--text); font-size: 11px; text-anchor: middle; pointer-events: none; }
    .flashcard-list {
      display: flex;
      flex-direction: column;
      gap: 12px;
      max-height: 480px;
      overflow-y: auto;
    }
    .flashcard {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px;
      transition: border-color 0.2s;
    }
    .flashcard:hover { border-color: var(--accent); }
    .flashcard-meta {
      font-size: 0.75rem;
      color: var(--text-muted);
      margin-bottom: 6px;
      display: flex;
      justify-content: space-between;
    }
    .flashcard-front {
      font-weight: 600;
      margin-bottom: 6px;
      color: var(--text);
    }
    .flashcard-back {
      font-size: 0.9rem;
      color: var(--text-muted);
      margin-bottom: 10px;
      border-top: 1px dashed var(--border);
      padding-top: 6px;
    }
    .btn {
      background: var(--accent);
      color: var(--bg);
      border: none;
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 0.8rem;
      font-weight: 600;
      cursor: pointer;
      transition: opacity 0.2s;
    }
    .btn:hover { opacity: 0.9; }
    .btn-approved {
      background: transparent;
      border: 1px solid var(--success);
      color: var(--success);
      cursor: default;
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>🧠 PKB Knowledge Dashboard</h1>
      <span class="badge">Vault: {{VAULT_PATH}}</span>
    </div>
    <div>
      <span id="status-pill" class="badge badge-success">● Projections Online</span>
    </div>
  </header>

  <div class="grid">
    <div class="card">
      <div class="card-title">Total Documents</div>
      <div id="stat-total" class="card-metric">-</div>
    </div>
    <div class="card">
      <div class="card-title">Synced Documents</div>
      <div id="stat-synced" class="card-metric">-</div>
    </div>
    <div class="card">
      <div class="card-title">Pending Sync</div>
      <div id="stat-pending" class="card-metric">-</div>
    </div>
    <div class="card">
      <div class="card-title">Projections Active</div>
      <div id="stat-projections" class="card-metric">-</div>
    </div>
  </div>

  <div class="split-view">
    <div>
      <div class="section-title">
        <span>Associative Graph (HippoRAG 2 Multi-Hop)</span>
        <span class="badge" id="graph-counts">0 nodes, 0 edges</span>
      </div>
      <div id="graph-container">
        <svg id="graph-svg" class="graph-svg"></svg>
      </div>
    </div>

    <div>
      <div class="section-title">
        <span>Staged Flashcard Review</span>
        <span class="badge" id="flashcard-counts">0 pending</span>
      </div>
      <div class="flashcard-list" id="flashcard-container">
        <p style="color: var(--text-muted); font-size: 0.9rem;">No flashcards staged for review.</p>
      </div>
    </div>
  </div>

  <script>
    async function loadStatus() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        document.getElementById('stat-total').textContent = data.total_documents;
        document.getElementById('stat-synced').textContent = data.synced_documents;
        document.getElementById('stat-pending').textContent = data.pending_documents;
        const projCount = Object.keys(data.projection_status || {}).length;
        document.getElementById('stat-projections').textContent = `${projCount} engines`;
      } catch (err) {
        console.error('Failed to load status:', err);
      }
    }

    async function loadGraph() {
      try {
        const res = await fetch('/api/graph');
        const data = await res.json();
        const nodes = data.nodes || [];
        const edges = data.edges || [];
        document.getElementById('graph-counts').textContent = `${nodes.length} nodes, ${edges.length} edges`;

        const svg = document.getElementById('graph-svg');
        svg.innerHTML = '';
        if (nodes.length === 0) {
          svg.innerHTML = '<text x="50%" y="50%" fill="#a6adc8" text-anchor="middle">No graph data indexed yet.</text>';
          return;
        }

        const width = svg.clientWidth || 600;
        const height = svg.clientHeight || 480;
        const radius = Math.min(width, height) * 0.38;
        const centerX = width / 2;
        const centerY = height / 2;

        const nodePos = {};
        nodes.forEach((n, idx) => {
          const angle = (idx / nodes.length) * 2 * Math.PI;
          nodePos[n.id] = {
            x: centerX + radius * Math.cos(angle),
            y: centerY + radius * Math.sin(angle),
            type: n.type
          };
        });

        // Draw edges
        edges.forEach(e => {
          const s = nodePos[e.source];
          const t = nodePos[e.target];
          if (s && t) {
            const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
            line.setAttribute('x1', s.x);
            line.setAttribute('y1', s.y);
            line.setAttribute('x2', t.x);
            line.setAttribute('y2', t.y);
            line.setAttribute('class', 'edge-link');
            svg.appendChild(line);
          }
        });

        // Draw nodes
        nodes.forEach(n => {
          const pos = nodePos[n.id];
          if (!pos) return;
          const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
          const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
          circle.setAttribute('cx', pos.x);
          circle.setAttribute('cy', pos.y);
          circle.setAttribute('r', pos.type === 'passage' ? 14 : 9);
          circle.setAttribute('class', pos.type === 'passage' ? 'node-passage' : 'node-phrase');

          const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
          text.setAttribute('x', pos.x);
          text.setAttribute('y', pos.y + (pos.type === 'passage' ? 24 : 18));
          text.setAttribute('class', 'node-label');
          text.textContent = (n.label || n.id).substring(0, 18);

          g.appendChild(circle);
          g.appendChild(text);
          svg.appendChild(g);
        });
      } catch (err) {
        console.error('Failed to load graph:', err);
      }
    }

    async function loadFlashcards() {
      try {
        const res = await fetch('/api/flashcards');
        const cards = await res.json();
        const container = document.getElementById('flashcard-container');
        const pending = cards.filter(c => c.status !== 'approved');
        document.getElementById('flashcard-counts').textContent = `${pending.length} pending`;

        if (!cards || cards.length === 0) {
          container.innerHTML = '<p style="color: var(--text-muted); font-size: 0.9rem;">No flashcards staged.</p>';
          return;
        }

        container.innerHTML = '';
        cards.forEach(c => {
          const div = document.createElement('div');
          div.className = 'flashcard';
          const isApproved = c.status === 'approved';
          div.innerHTML = `
            <div class="flashcard-meta">
              <span>${c.card_type || 'concept'} • ${c.source_note || 'note'}</span>
              <span>${isApproved ? '<span style="color: var(--success)">Approved</span>' : 'Pending'}</span>
            </div>
            <div class="flashcard-front">${c.front}</div>
            <div class="flashcard-back">${c.back}</div>
            ${isApproved
              ? '<button class="btn btn-approved" disabled>✓ Approved</button>'
              : `<button class="btn" onclick="approveCard('${c.id}', this)">Approve Card</button>`
            }
          `;
          container.appendChild(div);
        });
      } catch (err) {
        console.error('Failed to load flashcards:', err);
      }
    }

    async function approveCard(cardId, btn) {
      btn.textContent = 'Approving...';
      btn.disabled = true;
      try {
        const res = await fetch(`/api/flashcards/${encodeURIComponent(cardId)}/approve`, { method: 'POST' });
        if (res.ok) {
          btn.className = 'btn btn-approved';
          btn.textContent = '✓ Approved';
          loadFlashcards();
        } else {
          btn.disabled = false;
          btn.textContent = 'Retry Approval';
        }
      } catch (err) {
        console.error('Approval failed:', err);
        btn.disabled = false;
        btn.textContent = 'Retry Approval';
      }
    }

    window.addEventListener('DOMContentLoaded', () => {
      loadStatus();
      loadGraph();
      loadFlashcards();
    });
  </script>
</body>
</html>
"""
