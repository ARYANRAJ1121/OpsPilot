"""Web HITL approval UI + JSON API routes.

Auth model
----------
* Every data-bearing route (`/api/approvals*`) requires
  ``OPSPILOT_APPROVAL_API_TOKEN`` via ``Authorization: Bearer …`` or
  ``X-OpsPilot-Token``. Comparison is constant-time.
* With no token configured the API **fails closed** (401) unless
  ``OPSPILOT_APPROVALS_ALLOW_UNAUTHENTICATED=true`` is set explicitly for
  local development. Loopback is not trusted on its own, because tunnels
  (cloudflared, ngrok) also arrive from 127.0.0.1.
* ``/approvals`` serves a static shell with no incident data. The browser
  reads the token from the URL fragment (``#token=…``, never sent to the
  server, never logged) or localStorage, then calls the API with a header.
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from opspilot.approval_queue import get_by_thread, list_pending
from opspilot.config import get_settings
from opspilot.graph import resume_incident
from opspilot.schemas import HumanApprovalDecision

router = APIRouter(tags=["approvals"])


def _extract_token(authorization: str | None, x_token: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    if x_token:
        return x_token.strip() or None
    return None


def _check_token(authorization: str | None, x_token: str | None) -> None:
    settings = get_settings()
    expected = settings.approval_api_token
    if not expected:
        if settings.approvals_allow_unauthenticated:
            return
        raise HTTPException(
            status_code=401,
            detail="approvals API disabled: set OPSPILOT_APPROVAL_API_TOKEN "
            "(or OPSPILOT_APPROVALS_ALLOW_UNAUTHENTICATED=true for local dev only)",
        )
    provided = _extract_token(authorization, x_token)
    if provided is None or not hmac.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="invalid approval token")


@router.get("/api/approvals")
async def api_list_approvals(
    authorization: str | None = Header(default=None),
    x_opspilot_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_token(authorization, x_opspilot_token)
    items = [e.to_dict() for e in list_pending()]
    return {"count": len(items), "approvals": items}


@router.post("/api/approvals/{thread_id}/decide")
async def api_decide(
    thread_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_opspilot_token: str | None = Header(default=None),
) -> JSONResponse:
    _check_token(authorization, x_opspilot_token)
    body = await request.json()
    decision_raw = str(body.get("decision") or "").lower()
    try:
        decision = HumanApprovalDecision(decision_raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="decision must be approved|rejected")

    pending = get_by_thread(thread_id)
    if pending is None:
        raise HTTPException(status_code=404, detail="unknown thread_id")

    state = resume_incident(
        thread_id,
        {
            "request_id": pending.request_id,
            "decision": decision.value,
            "reviewer_id": str(body.get("reviewer_id") or "web-ui"),
            "notes": body.get("notes"),
        },
        persist=True,
    )
    return JSONResponse(
        {
            "status": "ok",
            "thread_id": thread_id,
            "decision": decision.value,
            "executed": state.get("execution") is not None,
            "escalated": state.get("escalation") is not None,
        }
    )


@router.get("/approvals", response_class=HTMLResponse)
async def approvals_page() -> str:
    """Operator UI shell. Holds no incident data; it loads via the token-gated API."""
    return _PAGE


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <meta name="referrer" content="no-referrer"/>
  <title>OpsPilot Approvals</title>
  <style>
    :root { --bg:#0f1419; --panel:#1a222c; --text:#e7eef7; --muted:#8b9bb0; --ok:#3d9a6a; --bad:#c44; --accent:#4f8cff; }
    * { box-sizing:border-box; }
    body { margin:0; font-family: "IBM Plex Sans", "Segoe UI", sans-serif; background:
      radial-gradient(1200px 600px at 10% -10%, #1c2a3d 0%, transparent 55%),
      radial-gradient(900px 500px at 100% 0%, #243018 0%, transparent 50%),
      var(--bg); color:var(--text); min-height:100vh; }
    main { max-width:820px; margin:0 auto; padding:2.5rem 1.25rem 4rem; }
    h1 { font-family:"IBM Plex Serif", Georgia, serif; font-weight:600; font-size:2.2rem; letter-spacing:-0.02em; margin:0 0 .35rem; }
    .sub { color:var(--muted); margin-bottom:1.75rem; }
    .card { background:color-mix(in srgb, var(--panel) 92%, white 8%); border:1px solid #2a3544; border-radius:12px; padding:1.1rem 1.2rem; margin-bottom:1rem; }
    .card h2 { margin:0 0 .5rem; font-size:1.05rem; }
    .muted { color:var(--muted); font-size:.9rem; }
    .actions { display:flex; gap:.6rem; margin-top:.85rem; }
    button { background:var(--ok); color:#04140c; border:0; border-radius:8px; padding:.55rem 1rem; font-weight:600; cursor:pointer; }
    button.danger { background:var(--bad); color:#fff; }
    .empty, .error { color:var(--muted); }
    .error { color:#f88; }
    code { font-size:.85em; }
    form.token { display:flex; gap:.5rem; margin-bottom:1.5rem; }
    form.token input { flex:1; padding:.5rem .7rem; border-radius:8px; border:1px solid #2a3544; background:var(--panel); color:var(--text); }
  </style>
</head>
<body>
  <main>
    <h1>OpsPilot</h1>
    <p class="sub">Pending human approvals</p>
    <form class="token" id="token-form" hidden>
      <input id="token-input" type="password" autocomplete="off" placeholder="Approval API token"/>
      <button type="submit">Save token</button>
    </form>
    <div id="list"><p class="empty">Loading…</p></div>
  </main>
  <script>
    const KEY = 'opspilot_token';
    function store(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch (e) {} }
    function load(k) { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } }
    // Token may arrive in the fragment (#token=…): never sent to the server.
    (function () {
      const h = new URLSearchParams(location.hash.slice(1)).get('token');
      if (h) { store(KEY, h); history.replaceState(null, '', location.pathname); }
    })();
    function headers() {
      const t = load(KEY);
      const h = {'Content-Type': 'application/json'};
      if (t) h['X-OpsPilot-Token'] = t;
      return h;
    }
    function el(tag, attrs, text) {
      const n = document.createElement(tag);
      Object.entries(attrs || {}).forEach(([k, v]) => n.setAttribute(k, v));
      if (text !== undefined) n.textContent = text;
      return n;
    }
    async function refresh() {
      const list = document.getElementById('list');
      const res = await fetch('/api/approvals', {headers: headers()});
      list.replaceChildren();
      if (res.status === 401) {
        document.getElementById('token-form').hidden = false;
        list.append(el('p', {class: 'error'}, (await res.json()).detail || 'Unauthorized'));
        return;
      }
      if (!res.ok) { list.append(el('p', {class: 'error'}, 'Failed to load: ' + res.status)); return; }
      const data = await res.json();
      if (!data.approvals.length) { list.append(el('p', {class: 'empty'}, 'No pending approvals.')); return; }
      for (const e of data.approvals) {
        const card = el('article', {class: 'card'});
        const h2 = el('h2', {}, String(e.event_id || '').slice(0, 8) + '… ');
        h2.append(el('span', {class: 'muted'}, e.source || 'unknown'));
        const tools = (e.proposals || []).map(p => p.tool_name || '?').join(', ') || '(none)';
        const thread = el('p', {class: 'muted'}, 'thread: ');
        thread.append(el('code', {}, e.thread_id));
        const actions = el('div', {class: 'actions'});
        const ok = el('button', {}, 'Approve');
        ok.onclick = () => decide(e.thread_id, 'approved');
        const no = el('button', {class: 'danger'}, 'Reject');
        no.onclick = () => decide(e.thread_id, 'rejected');
        actions.append(ok, no);
        card.append(h2, el('p', {}, (e.context_summary || 'No summary').slice(0, 280)),
                    el('p', {class: 'muted'}, 'tools: ' + tools), thread, actions);
        list.append(card);
      }
    }
    async function decide(threadId, decision) {
      const res = await fetch('/api/approvals/' + encodeURIComponent(threadId) + '/decide', {
        method: 'POST', headers: headers(), body: JSON.stringify({decision, reviewer_id: 'web-ui'})
      });
      if (!res.ok) { alert('Failed: ' + (await res.text())); return; }
      refresh();
    }
    document.getElementById('token-form').addEventListener('submit', (ev) => {
      ev.preventDefault();
      store(KEY, document.getElementById('token-input').value.trim());
      document.getElementById('token-form').hidden = true;
      refresh();
    });
    refresh();
  </script>
</body>
</html>"""
