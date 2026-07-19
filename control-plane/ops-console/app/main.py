"""
Ops Console — FastAPI + server-rendered HTML.
Single pane for cases, proposals, verify history, learning metrics.
"""

import os
import logging
from typing import Optional

import requests
import uvicorn
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("ops-console")

app = FastAPI(title="HealOps Ops Console", version="2.0.0")

CASE_BOARD_URL = os.getenv("CASE_BOARD_URL", "http://case-board:8102")
PULSE_URL = os.getenv("PULSE_DETECTOR_URL", "http://pulse-detector:8101")
BRAIN_URL = os.getenv("HEAL_BRAIN_URL", "http://heal-brain:8103")
ACTUATOR_URL = os.getenv("ACTUATOR_URL", "http://actuator:8104")
VERIFIER_URL = os.getenv("VERIFIER_URL", "http://verifier:8105")
LEARNING_URL = os.getenv("LEARNING_URL", "http://learning-loop:8106")
GRAFANA_PUBLIC_URL = os.getenv("GRAFANA_PUBLIC_URL", "http://localhost:3000")


def safe_get(url, default=None):
    try:
        r = requests.get(url, timeout=4)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.debug(f"GET {url}: {e}")
        return default if default is not None else {}


def page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{title} · HealOps</title>
  <style>
    :root {{
      --bg: #0b1220; --card: #121a2b; --line: #243049;
      --text: #e8eefc; --muted: #93a4c3; --accent: #3dd6c6;
      --warn: #f0b429; --bad: #f07178; --ok: #7fd99a;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: "Segoe UI", system-ui, sans-serif;
      background: radial-gradient(1200px 600px at 10% -10%, #16324f 0%, var(--bg) 55%);
      color: var(--text); min-height: 100vh;
    }}
    header {{
      display: flex; gap: 1rem; align-items: center; justify-content: space-between;
      padding: 1rem 1.5rem; border-bottom: 1px solid var(--line);
      background: rgba(10,16,28,.75); backdrop-filter: blur(8px); position: sticky; top: 0;
    }}
    .brand {{ font-weight: 700; letter-spacing: .04em; }}
    .brand span {{ color: var(--accent); }}
    nav a {{
      color: var(--muted); text-decoration: none; margin-left: 1rem; font-size: .95rem;
    }}
    nav a:hover {{ color: var(--accent); }}
    main {{ padding: 1.25rem 1.5rem 3rem; max-width: 1200px; margin: 0 auto; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(180px,1fr)); gap: 1rem; }}
    .card {{
      background: var(--card); border: 1px solid var(--line); border-radius: 12px;
      padding: 1rem 1.1rem; box-shadow: 0 8px 24px rgba(0,0,0,.25);
    }}
    h1,h2 {{ margin: 0 0 .75rem; font-weight: 600; }}
    h1 {{ font-size: 1.35rem; }}
    h2 {{ font-size: 1.05rem; color: var(--accent); }}
    .muted {{ color: var(--muted); font-size: .9rem; }}
    .kpi {{ font-size: 1.8rem; font-weight: 700; }}
    table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
    th, td {{ text-align: left; padding: .55rem .4rem; border-bottom: 1px solid var(--line); vertical-align: top; }}
    th {{ color: var(--muted); font-weight: 600; }}
    .tag {{
      display: inline-block; padding: .15rem .5rem; border-radius: 999px;
      font-size: .75rem; border: 1px solid var(--line);
    }}
    .tag.ok {{ color: var(--ok); border-color: #2f6b45; }}
    .tag.warn {{ color: var(--warn); border-color: #7a5b12; }}
    .tag.bad {{ color: var(--bad); border-color: #7a3038; }}
    .btn {{
      display: inline-block; background: var(--accent); color: #06241f; border: 0;
      padding: .45rem .8rem; border-radius: 8px; font-weight: 600; cursor: pointer;
      text-decoration: none; font-size: .85rem;
    }}
    .btn.secondary {{ background: transparent; color: var(--text); border: 1px solid var(--line); }}
    pre {{
      white-space: pre-wrap; word-break: break-word; background: #0a101c;
      padding: .75rem; border-radius: 8px; border: 1px solid var(--line); font-size: .8rem;
    }}
    .row {{ display: flex; gap: .5rem; flex-wrap: wrap; margin: .5rem 0 1rem; }}
  </style>
</head>
<body>
  <header>
    <div class="brand">Heal<span>Ops</span> · Clinical AIOps</div>
    <nav>
      <a href="/">Dashboard</a>
      <a href="/cases">Cases</a>
      <a href="/pipeline">DDV Pipeline</a>
      <a href="/learning">Learning</a>
      <a href="{GRAFANA_PUBLIC_URL}" target="_blank">Grafana</a>
    </nav>
  </header>
  <main>{body}</main>
</body>
</html>"""


@app.get("/health")
def health():
    return {"status": "healthy", "service": "ops-console", "platform": "healops"}


@app.get("/", response_class=HTMLResponse)
def dashboard():
    cases = safe_get(f"{CASE_BOARD_URL}/cases?limit=50", {"cases": []}).get("cases", [])
    open_n = sum(1 for c in cases if c.get("status") in ("open", "healing", "analyzing"))
    resolved = sum(1 for c in cases if c.get("status") == "resolved")
    escalated = sum(1 for c in cases if c.get("status") == "escalated")
    qa = safe_get(f"{LEARNING_URL}/v1/qa/metrics", {})
    table = "".join(
        f"<tr><td><a href='/cases/{c['id']}'>{c['id']}</a></td>"
        f"<td>{c.get('service','')}</td>"
        f"<td><span class='tag {'ok' if c.get('status')=='resolved' else 'warn' if c.get('status')!='escalated' else 'bad'}'>{c.get('status')}</span></td>"
        f"<td>{c.get('confidence_score',0)}</td>"
        f"<td class='muted'>{(c.get('explanation') or '')[:80]}</td></tr>"
        for c in cases[:12]
    ) or "<tr><td colspan='5' class='muted'>No cases yet — run demo load / chaos</td></tr>"

    body = f"""
    <h1>Clinical pathway control plane</h1>
    <p class="muted">Detect (Pulse) → Decide (Heal-Brain) → Actuate → <b>Verify</b> → Learn</p>
    <div class="grid" style="margin:1rem 0 1.5rem">
      <div class="card"><div class="muted">Open / healing</div><div class="kpi">{open_n}</div></div>
      <div class="card"><div class="muted">Resolved</div><div class="kpi" style="color:var(--ok)">{resolved}</div></div>
      <div class="card"><div class="muted">Escalated</div><div class="kpi" style="color:var(--bad)">{escalated}</div></div>
      <div class="card"><div class="muted">Heal success</div><div class="kpi">{(qa.get('heal_success_rate') or 0):.0%}</div></div>
    </div>
    <div class="row">
      <form method="post" action="/actions/detect"><button class="btn" type="submit">Force pulse detect</button></form>
      <a class="btn secondary" href="/cases">All cases</a>
      <a class="btn secondary" href="{GRAFANA_PUBLIC_URL}" target="_blank">Open Grafana</a>
    </div>
    <div class="card">
      <h2>Recent cases</h2>
      <table>
        <tr><th>Case</th><th>Service</th><th>Status</th><th>Conf</th><th>Explanation</th></tr>
        {table}
      </table>
    </div>
    """
    return HTMLResponse(page("Dashboard", body))


@app.get("/cases", response_class=HTMLResponse)
def cases_page():
    cases = safe_get(f"{CASE_BOARD_URL}/cases?limit=100", {"cases": []}).get("cases", [])
    rows = "".join(
        f"<tr><td><a href='/cases/{c['id']}'>{c['id']}</a></td>"
        f"<td>{c.get('service')}</td><td>{c.get('status')}</td>"
        f"<td>{c.get('confidence_score')}</td><td class='muted'>{c.get('created_at','')[:19]}</td></tr>"
        for c in cases
    ) or "<tr><td colspan='5'>Empty</td></tr>"
    body = f"""
    <h1>Case board</h1>
    <div class="card"><table>
      <tr><th>ID</th><th>Service</th><th>Status</th><th>Conf</th><th>Opened</th></tr>
      {rows}
    </table></div>
    """
    return HTMLResponse(page("Cases", body))


@app.get("/cases/{case_id}", response_class=HTMLResponse)
def case_detail(case_id: str):
    c = safe_get(f"{CASE_BOARD_URL}/cases/{case_id}", {})
    if not c:
        return HTMLResponse(page("Missing", f"<h1>Case {case_id} not found</h1>"), status_code=404)
    links = safe_get(f"{CASE_BOARD_URL}/cases/{case_id}/observability-links", {})
    topo = safe_get(f"{CASE_BOARD_URL}/cases/{case_id}/topology", {})
    link_html = ""
    if links.get("links"):
        link_html = (
            f"<a class='btn secondary' target='_blank' href='{links['links'].get('trace_url','#')}'>View Trace</a> "
            f"<a class='btn secondary' target='_blank' href='{links['links'].get('logs_url','#')}'>View Logs</a>"
        )
    proposals = safe_get(f"{ACTUATOR_URL}/proposals", {"proposals": []}).get("proposals", [])
    related = [p for p in proposals if p.get("case_id") == case_id]
    prop_html = "".join(
        f"<li><b>{p['proposal_id']}</b> {p.get('action')} on {p.get('service')} "
        f"— <span class='tag'>{p.get('status')}</span> "
        f"{'<form style=\"display:inline\" method=\"post\" action=\"/actions/approve\"><input type=hidden name=proposal_id value=\"'+p['proposal_id']+'\"/><button class=btn type=submit>Approve</button></form>' if p.get('status')=='pending_approval' else ''}"
        f"</li>"
        for p in related
    ) or "<li class='muted'>No proposals yet</li>"

    body = f"""
    <h1>{case_id}</h1>
    <p class="muted">{c.get('title')} · {c.get('service')} · conf={c.get('confidence_score')}</p>
    <div class="row">{link_html}
      <form method="post" action="/actions/feedback"><input type="hidden" name="case_id" value="{case_id}"/>
        <input type="hidden" name="rating" value="up"/><button class="btn" type="submit">👍 Helpful</button></form>
      <form method="post" action="/actions/feedback"><input type="hidden" name="case_id" value="{case_id}"/>
        <input type="hidden" name="rating" value="down"/><button class="btn secondary" type="submit">👎 FP / wrong</button></form>
    </div>
    <div class="grid">
      <div class="card"><h2>Explanation</h2><pre>{c.get('explanation') or '—'}</pre></div>
      <div class="card"><h2>Topology</h2><pre>{topo}</pre></div>
    </div>
    <div class="card" style="margin-top:1rem"><h2>Decision</h2><pre>{c.get('decision') or '—'}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>RCA</h2><pre>{c.get('rca_result') or '—'}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>Remediation</h2><pre>{c.get('remediation') or '—'}</pre>
      <h2>Proposals</h2><ul>{prop_html}</ul></div>
    <div class="card" style="margin-top:1rem"><h2>Verification (DDV)</h2><pre>{c.get('verification') or '—'}</pre></div>
    """
    return HTMLResponse(page(case_id, body))


@app.get("/pipeline", response_class=HTMLResponse)
def pipeline():
    table = safe_get(f"{BRAIN_URL}/v1/decision-table", {})
    hist = safe_get(f"{VERIFIER_URL}/v1/history?limit=15", {"results": []}).get("results", [])
    rows = "".join(
        f"<tr><td>{h.get('case_id')}</td><td>{h.get('service')}</td>"
        f"<td><span class='tag {'ok' if h.get('next_action')=='DONE' else 'warn'}'>{h.get('next_action')}</span></td>"
        f"<td class='muted'>{h.get('reason','')[:90]}</td></tr>"
        for h in reversed(hist)
    ) or "<tr><td colspan='4'>No verify runs yet</td></tr>"
    body = f"""
    <h1>Detect → Decide → Verify</h1>
    <p class="muted">Capstone-style closed loop — verifier is first-class, not an afterthought.</p>
    <div class="card"><h2>Decision bands</h2><pre>{table}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>Recent verifications</h2>
      <table><tr><th>Case</th><th>Service</th><th>Next</th><th>Reason</th></tr>{rows}</table>
    </div>
    """
    return HTMLResponse(page("Pipeline", body))


@app.get("/learning", response_class=HTMLResponse)
def learning():
    qa = safe_get(f"{LEARNING_URL}/v1/qa/metrics", {})
    report = safe_get(f"{LEARNING_URL}/v1/qa/tuning/report", {})
    tips = "".join(f"<li>{t}</li>" for t in report.get("tips", []))
    body = f"""
    <h1>Learning loop</h1>
    <div class="grid">
      <div class="card"><div class="muted">Positive feedback</div><div class="kpi">{qa.get('feedback_positive_rate') if qa.get('feedback_positive_rate') is not None else 'n/a'}</div></div>
      <div class="card"><div class="muted">Heal success</div><div class="kpi">{qa.get('heal_success_rate') if qa.get('heal_success_rate') is not None else 'n/a'}</div></div>
      <div class="card"><div class="muted">Verify DONE</div><div class="kpi">{qa.get('verify_done',0)}</div></div>
      <div class="card"><div class="muted">Thumbs down (FP est.)</div><div class="kpi">{qa.get('false_positive_estimate',0)}</div></div>
    </div>
    <div class="card" style="margin-top:1rem">
      <h2>Advisory tuning (never auto-applied)</h2>
      <ul>{tips or '<li>No tips</li>'}</ul>
      <pre>{report}</pre>
    </div>
    """
    return HTMLResponse(page("Learning", body))


@app.post("/actions/detect")
def force_detect():
    try:
        requests.post(f"{PULSE_URL}/detect", timeout=10)
    except Exception:
        pass
    return RedirectResponse("/", status_code=303)


@app.post("/actions/approve")
def approve_action(proposal_id: str = Form(...)):
    try:
        requests.post(f"{ACTUATOR_URL}/approve", json={"proposal_id": proposal_id, "approved_by": "console"}, timeout=8)
    except Exception:
        pass
    return RedirectResponse("/cases", status_code=303)


@app.post("/actions/feedback")
def feedback_action(case_id: str = Form(...), rating: str = Form(...)):
    try:
        requests.post(
            f"{LEARNING_URL}/v1/feedback",
            json={"case_id": case_id, "rating": rating, "reviewer": "console"},
            timeout=5,
        )
    except Exception:
        pass
    return RedirectResponse(f"/cases/{case_id}", status_code=303)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8200")))
