"""
Ops Console — FastAPI HTML.
Cases, pipeline, error-vault (misdiagnoses + precision/recall). No online learning UI.
"""

import os
import logging
import json

import requests
import uvicorn
from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("ops-console")

app = FastAPI(title="HealOps Ops Console", version="2.1.0")

CASE_BOARD_URL = os.getenv("CASE_BOARD_URL", "http://case-board:8102")
PULSE_URL = os.getenv("PULSE_DETECTOR_URL", "http://pulse-detector:8101")
BRAIN_URL = os.getenv("HEAL_BRAIN_URL", "http://heal-brain:8103")
ACTUATOR_URL = os.getenv("ACTUATOR_URL", "http://actuator:8104")
VERIFIER_URL = os.getenv("VERIFIER_URL", "http://verifier:8105")
VAULT_URL = os.getenv("ERROR_VAULT_URL", "http://error-vault:8106")
GRAFANA_PUBLIC_URL = os.getenv("GRAFANA_PUBLIC_URL", "http://localhost:3000")


def safe_get(url, default=None):
    try:
        r = requests.get(url, timeout=4)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.debug(f"GET {url}: {e}")
        return default if default is not None else {}


def fmt_pct(v):
    if v is None:
        return "n/a"
    return f"{float(v) * 100:.1f}%"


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
    nav a {{ color: var(--muted); text-decoration: none; margin-left: 1rem; font-size: .95rem; }}
    nav a:hover {{ color: var(--accent); }}
    main {{ padding: 1.25rem 1.5rem 3rem; max-width: 1200px; margin: 0 auto; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(150px,1fr)); gap: 1rem; }}
    .card {{
      background: var(--card); border: 1px solid var(--line); border-radius: 12px;
      padding: 1rem 1.1rem; box-shadow: 0 8px 24px rgba(0,0,0,.25);
    }}
    h1,h2 {{ margin: 0 0 .75rem; font-weight: 600; }}
    h1 {{ font-size: 1.35rem; }}
    h2 {{ font-size: 1.05rem; color: var(--accent); }}
    .muted {{ color: var(--muted); font-size: .9rem; }}
    .kpi {{ font-size: 1.65rem; font-weight: 700; }}
    table {{ width: 100%; border-collapse: collapse; font-size: .88rem; }}
    th, td {{ text-align: left; padding: .5rem .35rem; border-bottom: 1px solid var(--line); vertical-align: top; }}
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
      padding: .75rem; border-radius: 8px; border: 1px solid var(--line); font-size: .78rem;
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
      <a href="/vault">Error Vault</a>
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
    q = safe_get(f"{VAULT_URL}/v1/quality", {})
    m = q.get("metrics") or {}
    c = q.get("confusion") or {}

    table = "".join(
        f"<tr><td><a href='/cases/{x['id']}'>{x['id']}</a></td>"
        f"<td>{x.get('service','')}</td>"
        f"<td><span class='tag {'ok' if x.get('status')=='resolved' else 'warn' if x.get('status')!='escalated' else 'bad'}'>{x.get('status')}</span></td>"
        f"<td>{x.get('confidence_score',0)}</td>"
        f"<td class='muted'>{(x.get('explanation') or '')[:80]}</td></tr>"
        for x in cases[:12]
    ) or "<tr><td colspan='5' class='muted'>No cases yet — run demo load / chaos</td></tr>"

    body = f"""
    <h1>Clinical pathway control plane</h1>
    <p class="muted">Detect → Decide → Actuate → <b>Verify</b>. Wrong outcomes go to <b>Error Vault</b> (offline only — no auto-learn).</p>
    <div class="grid" style="margin:1rem 0 1.5rem">
      <div class="card"><div class="muted">Open / healing</div><div class="kpi">{open_n}</div></div>
      <div class="card"><div class="muted">Resolved</div><div class="kpi" style="color:var(--ok)">{resolved}</div></div>
      <div class="card"><div class="muted">Escalated</div><div class="kpi" style="color:var(--bad)">{escalated}</div></div>
      <div class="card"><div class="muted">Precision</div><div class="kpi">{fmt_pct(m.get('precision'))}</div></div>
      <div class="card"><div class="muted">Recall</div><div class="kpi">{fmt_pct(m.get('recall'))}</div></div>
      <div class="card"><div class="muted">F1</div><div class="kpi">{fmt_pct(m.get('f1'))}</div></div>
      <div class="card"><div class="muted">RCA accuracy</div><div class="kpi">{fmt_pct(m.get('rca_accuracy'))}</div></div>
      <div class="card"><div class="muted">Labeled samples</div><div class="kpi">{q.get('sample_size', 0)}</div></div>
    </div>
    <div class="card" style="margin-bottom:1rem">
      <h2>Confusion (offline labels)</h2>
      <p class="muted">TP={c.get('tp')} · FP={c.get('fp')} · FN={c.get('fn')} · TN={c.get('tn')} · wrong_rca={c.get('wrong_rca')}</p>
    </div>
    <div class="row">
      <form method="post" action="/actions/detect"><button class="btn" type="submit">Force pulse detect</button></form>
      <a class="btn secondary" href="/vault">Error Vault &amp; metrics</a>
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
        f"— <span class='tag'>{p.get('status')}</span></li>"
        for p in related
    ) or "<li class='muted'>No proposals yet</li>"

    body = f"""
    <h1>{case_id}</h1>
    <p class="muted">{c.get('title')} · {c.get('service')} · conf={c.get('confidence_score')}</p>
    <div class="row">{link_html}
      <form method="post" action="/actions/vault-fp">
        <input type="hidden" name="case_id" value="{case_id}"/>
        <input type="hidden" name="service" value="{c.get('service','')}"/>
        <button class="btn secondary" type="submit">Archive as false positive</button>
      </form>
      <form method="post" action="/actions/vault-wrong">
        <input type="hidden" name="case_id" value="{case_id}"/>
        <input type="hidden" name="service" value="{c.get('service','')}"/>
        <button class="btn secondary" type="submit">Archive wrong RCA</button>
      </form>
    </div>
    <div class="grid">
      <div class="card"><h2>Explanation</h2><pre>{c.get('explanation') or '—'}</pre></div>
      <div class="card"><h2>Topology</h2><pre>{json.dumps(topo, indent=2)}</pre></div>
    </div>
    <div class="card" style="margin-top:1rem"><h2>Decision</h2><pre>{c.get('decision') or '—'}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>RCA</h2><pre>{c.get('rca_result') or '—'}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>Remediation</h2><pre>{c.get('remediation') or '—'}</pre>
      <h2>Proposals</h2><ul>{prop_html}</ul></div>
    <div class="card" style="margin-top:1rem"><h2>Verification</h2><pre>{c.get('verification') or '—'}</pre></div>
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
    <p class="muted">Verifier is first-class. Failed heals are archived to Error Vault — never auto-retrain online.</p>
    <div class="card"><h2>Decision bands</h2><pre>{json.dumps(table, indent=2)}</pre></div>
    <div class="card" style="margin-top:1rem"><h2>Recent verifications</h2>
      <table><tr><th>Case</th><th>Service</th><th>Next</th><th>Reason</th></tr>{rows}</table>
    </div>
    """
    return HTMLResponse(page("Pipeline", body))


@app.get("/vault", response_class=HTMLResponse)
def vault_page():
    q = safe_get(f"{VAULT_URL}/v1/quality", {})
    stats = safe_get(f"{VAULT_URL}/v1/stats", {})
    m = q.get("metrics") or {}
    conf = q.get("confusion") or {}
    defs = q.get("definitions") or {}
    errs = safe_get(f"{VAULT_URL}/v1/misdiagnoses?limit=30", {"misdiagnoses": []}).get("misdiagnoses", [])
    labels = safe_get(f"{VAULT_URL}/v1/labels?limit=40", {"labels": []}).get("labels", [])

    err_rows = "".join(
        f"<tr><td>{e.get('id')}</td><td>{e.get('case_id')}</td><td>{e.get('service')}</td>"
        f"<td><span class='tag warn'>{e.get('category')}</span></td>"
        f"<td class='muted'>{(e.get('summary') or '')[:100]}</td>"
        f"<td class='muted'>{e.get('predicted_root_cause','')}</td>"
        f"<td class='muted'>{e.get('actual_root_cause','')}</td></tr>"
        for e in errs
    ) or "<tr><td colspan='7'>Empty vault</td></tr>"

    lab_rows = "".join(
        f"<tr><td>{x.get('scenario_id') or x.get('id')}</td><td>{x.get('service')}</td>"
        f"<td>{x.get('outcome')}</td><td class='muted'>{x.get('predicted')}</td>"
        f"<td class='muted'>{x.get('ground_truth')}</td><td class='muted'>{x.get('source')}</td></tr>"
        for x in labels
    ) or "<tr><td colspan='6'>No labels</td></tr>"

    body = f"""
    <h1>Error Vault</h1>
    <p class="muted">
      Offline store for wrong diagnoses / FPs / failed heals.
      <b>No online learning</b> — export JSONL later to upgrade models offline (avoids burning cost on bad paths).
    </p>
    <div class="grid" style="margin:1rem 0">
      <div class="card"><div class="muted">Precision</div><div class="kpi">{fmt_pct(m.get('precision'))}</div></div>
      <div class="card"><div class="muted">Recall</div><div class="kpi">{fmt_pct(m.get('recall'))}</div></div>
      <div class="card"><div class="muted">F1</div><div class="kpi">{fmt_pct(m.get('f1'))}</div></div>
      <div class="card"><div class="muted">Specificity</div><div class="kpi">{fmt_pct(m.get('specificity'))}</div></div>
      <div class="card"><div class="muted">Accuracy</div><div class="kpi">{fmt_pct(m.get('accuracy'))}</div></div>
      <div class="card"><div class="muted">RCA accuracy</div><div class="kpi">{fmt_pct(m.get('rca_accuracy'))}</div></div>
    </div>
    <div class="card">
      <h2>Confusion matrix</h2>
      <p>TP={conf.get('tp')} · FP={conf.get('fp')} · FN={conf.get('fn')} · TN={conf.get('tn')} · wrong_rca={conf.get('wrong_rca')}</p>
      <p class="muted">Samples={q.get('sample_size')} · Archived misdiagnoses={stats.get('total_misdiagnoses', q.get('misdiagnoses_archived', 0))}</p>
      <pre>{json.dumps(defs, indent=2)}</pre>
    </div>
    <div class="row" style="margin-top:1rem">
      <a class="btn secondary" href="{VAULT_URL}/v1/export" target="_blank">Export JSONL</a>
      <a class="btn secondary" href="{VAULT_URL}/v1/quality" target="_blank">Raw /v1/quality JSON</a>
    </div>
    <div class="card" style="margin-top:1rem">
      <h2>Archived misdiagnoses</h2>
      <table>
        <tr><th>ID</th><th>Case</th><th>Service</th><th>Category</th><th>Summary</th><th>Predicted</th><th>Actual</th></tr>
        {err_rows}
      </table>
    </div>
    <div class="card" style="margin-top:1rem">
      <h2>Labeled outcomes (for P/R)</h2>
      <table>
        <tr><th>Scenario</th><th>Service</th><th>Outcome</th><th>Predicted</th><th>Ground truth</th><th>Source</th></tr>
        {lab_rows}
      </table>
    </div>
    """
    return HTMLResponse(page("Error Vault", body))


@app.post("/actions/detect")
def force_detect():
    try:
        requests.post(f"{PULSE_URL}/detect", timeout=10)
    except Exception:
        pass
    return RedirectResponse("/", status_code=303)


@app.post("/actions/vault-fp")
def vault_fp(case_id: str = Form(...), service: str = Form("")):
    try:
        requests.post(
            f"{VAULT_URL}/v1/misdiagnoses",
            json={
                "case_id": case_id,
                "service": service,
                "category": "false_positive",
                "summary": f"Operator marked FP for {case_id}",
                "reviewer": "console",
            },
            timeout=5,
        )
        requests.post(
            f"{VAULT_URL}/v1/labels",
            json={
                "case_id": case_id,
                "service": service,
                "outcome": "fp",
                "source": "human",
                "notes": "console FP",
            },
            timeout=5,
        )
    except Exception:
        pass
    return RedirectResponse(f"/cases/{case_id}", status_code=303)


@app.post("/actions/vault-wrong")
def vault_wrong(case_id: str = Form(...), service: str = Form("")):
    try:
        requests.post(
            f"{VAULT_URL}/v1/misdiagnoses",
            json={
                "case_id": case_id,
                "service": service,
                "category": "wrong_rca",
                "summary": f"Operator marked wrong RCA for {case_id}",
                "reviewer": "console",
            },
            timeout=5,
        )
        requests.post(
            f"{VAULT_URL}/v1/labels",
            json={
                "case_id": case_id,
                "service": service,
                "outcome": "wrong_rca",
                "source": "human",
                "notes": "console wrong RCA",
            },
            timeout=5,
        )
    except Exception:
        pass
    return RedirectResponse(f"/cases/{case_id}", status_code=303)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8200")))
