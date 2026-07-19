"""
Case Board — clinical-ops cases.
Consumes Redis Stream healops:pulses → correlates → opens cases → asks Heal-Brain.
"""

import os
import json
import time
import uuid
import logging
import threading
import sqlite3
from datetime import datetime, timezone
from typing import Optional

import redis
import requests
import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("case-board")

app = FastAPI(title="HealOps Case Board", version="2.0.0")

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
HEAL_BRAIN_URL = os.getenv("HEAL_BRAIN_URL", "http://heal-brain:8103")
GRAFANA_PUBLIC_URL = os.getenv("GRAFANA_PUBLIC_URL", "http://localhost:3000")
TEMPO_DATASOURCE_UID = os.getenv("TEMPO_DATASOURCE_UID", "tempo")
LOKI_DATASOURCE_UID = os.getenv("LOKI_DATASOURCE_UID", "loki")
DB_PATH = os.getenv("DB_PATH", "/app/data/cases.db")
PULSE_STREAM = os.getenv("PULSE_STREAM", "healops:pulses")
CORRELATION_WINDOW_SECONDS = int(os.getenv("CORRELATION_WINDOW_SECONDS", "120"))
CONSUMER_GROUP = "case-board"
CONSUMER_NAME = os.getenv("HOSTNAME", "case-board-1")

prom_metrics = {
    "cases_opened_total": 0,
    "cases_correlated_total": 0,
    "cases_resolved_total": 0,
}


def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cases (
            id TEXT PRIMARY KEY,
            service TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            severity TEXT DEFAULT 'warning',
            title TEXT,
            explanation TEXT,
            confidence_score REAL DEFAULT 0,
            confidence_breakdown TEXT,
            metrics_snapshot TEXT,
            rca_result TEXT,
            decision TEXT,
            remediation TEXT,
            verification TEXT,
            feedback TEXT,
            trace_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            resolved_at TEXT
        )
        """
    )
    conn.commit()
    return conn


def open_or_correlate(pulse: dict) -> dict:
    service = pulse["service"]
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()

    row = conn.execute(
        "SELECT * FROM cases WHERE service = ? AND status IN ('open','healing') "
        "ORDER BY created_at DESC LIMIT 1",
        (service,),
    ).fetchone()

    if row:
        case_id = row["id"]
        old = row["explanation"] or ""
        new = pulse.get("explanation", "")
        merged = f"{old}\n---\n{new}" if old else new
        conn.execute(
            "UPDATE cases SET explanation=?, confidence_score=?, updated_at=?, metrics_snapshot=? WHERE id=?",
            (
                merged,
                pulse.get("confidence", {}).get("score", 0),
                now,
                json.dumps(pulse.get("metrics_snapshot", {})),
                case_id,
            ),
        )
        conn.commit()
        conn.close()
        prom_metrics["cases_correlated_total"] += 1
        logger.info(f"[CORRELATE] {service} → {case_id}")
        return {"case_id": case_id, "action": "correlated"}

    case_id = f"CASE-{uuid.uuid4().hex[:8].upper()}"
    conf = pulse.get("confidence", {})
    title = f"Clinical pathway pulse on {service}"
    explanation = pulse.get("explanation", "")
    conn.execute(
        """INSERT INTO cases
           (id, service, title, explanation, confidence_score, confidence_breakdown,
            metrics_snapshot, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            case_id,
            service,
            title,
            explanation,
            conf.get("score", 0),
            json.dumps(conf.get("breakdown", {})),
            json.dumps(pulse.get("metrics_snapshot", {})),
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    prom_metrics["cases_opened_total"] += 1
    logger.info(f"[OPEN] {case_id} {service}")

    try:
        requests.post(
            f"{HEAL_BRAIN_URL}/v1/decide",
            json={
                "case_id": case_id,
                "service": service,
                "confidence": conf,
                "explanation": explanation,
                "metrics_snapshot": pulse.get("metrics_snapshot", {}),
                "detectors": pulse.get("detectors", []),
            },
            timeout=8,
        )
    except Exception as e:
        logger.warning(f"Heal-Brain notify failed: {e}")

    return {"case_id": case_id, "action": "opened"}


def ensure_consumer_group(r):
    try:
        r.xgroup_create(PULSE_STREAM, CONSUMER_GROUP, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            logger.warning(f"xgroup_create: {e}")


def consume_pulses():
    logger.info("Pulse stream consumer starting")
    time.sleep(8)
    while True:
        try:
            r = redis.from_url(REDIS_URL, decode_responses=True)
            ensure_consumer_group(r)
            while True:
                messages = r.xreadgroup(
                    CONSUMER_GROUP,
                    CONSUMER_NAME,
                    {PULSE_STREAM: ">"},
                    count=10,
                    block=5000,
                )
                if not messages:
                    continue
                for _stream, entries in messages:
                    for msg_id, fields in entries:
                        try:
                            payload = fields.get("payload", "{}")
                            pulse = json.loads(payload)
                            open_or_correlate(pulse)
                            r.xack(PULSE_STREAM, CONSUMER_GROUP, msg_id)
                        except Exception as e:
                            logger.error(f"Handle pulse {msg_id}: {e}")
        except Exception as e:
            logger.warning(f"Consumer error: {e}; retry 5s")
            time.sleep(5)


@app.on_event("startup")
def start_consumer():
    threading.Thread(target=consume_pulses, daemon=True).start()


@app.get("/health")
def health():
    return {"status": "healthy", "service": "case-board", "platform": "healops"}


@app.get("/cases")
def list_cases(limit: int = Query(20, ge=1, le=100), status: Optional[str] = None):
    conn = get_db()
    if status:
        rows = conn.execute(
            "SELECT * FROM cases WHERE status=? ORDER BY created_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM cases ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return {"cases": [dict(r) for r in rows]}


@app.get("/cases/{case_id}")
def get_case(case_id: str):
    conn = get_db()
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Case not found")
    return dict(row)


@app.patch("/cases/{case_id}")
def patch_case(case_id: str, updates: dict):
    conn = get_db()
    row = conn.execute("SELECT id FROM cases WHERE id=?", (case_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Case not found")

    allowed = {
        "status", "rca_result", "decision", "remediation", "verification",
        "feedback", "severity", "trace_id", "resolved_at", "explanation",
        "confidence_score",
    }
    sets, vals = [], []
    for k, v in updates.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(json.dumps(v) if isinstance(v, (dict, list)) else v)
    if sets:
        sets.append("updated_at=?")
        vals.append(datetime.now(timezone.utc).isoformat())
        vals.append(case_id)
        conn.execute(f"UPDATE cases SET {', '.join(sets)} WHERE id=?", vals)
        conn.commit()
    if updates.get("status") == "resolved":
        prom_metrics["cases_resolved_total"] += 1
    conn.close()
    return {"status": "updated", "case_id": case_id}


@app.get("/cases/{case_id}/observability-links")
def observability_links(case_id: str):
    conn = get_db()
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Case not found")
    service = row["service"]
    trace_id = row["trace_id"]
    if trace_id:
        trace_url = (
            f"{GRAFANA_PUBLIC_URL}/explore?orgId=1&left="
            f'{{"datasource":"{TEMPO_DATASOURCE_UID}","queries":[{{"refId":"A","queryType":"traceql","query":"{trace_id}"}}]}}'
        )
    else:
        trace_url = (
            f"{GRAFANA_PUBLIC_URL}/explore?orgId=1&left="
            f'{{"datasource":"{TEMPO_DATASOURCE_UID}","queries":[{{"refId":"A","queryType":"traceql","query":"{{{{resource.service.name=\\"{service}\\\"}}}}"}}]}}'
        )
    logs_url = (
        f"{GRAFANA_PUBLIC_URL}/explore?orgId=1&left="
        f'{{"datasource":"{LOKI_DATASOURCE_UID}","queries":[{{"refId":"A","expr":"{{service_name=\\"{service}\\\"}}"}}]}}'
    )
    return {
        "case_id": case_id,
        "service": service,
        "links": {"trace_url": trace_url, "logs_url": logs_url},
    }


@app.get("/cases/{case_id}/topology")
def case_topology(case_id: str):
    import yaml

    conn = get_db()
    row = conn.execute("SELECT service FROM cases WHERE id=?", (case_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Case not found")
    service = row["service"]
    try:
        with open("/app/config/service_topology.yaml") as f:
            services = yaml.safe_load(f).get("services", {})
        downstream = services.get(service, {}).get("dependencies", [])
        upstream = [s for s, cfg in services.items() if service in cfg.get("dependencies", [])]
        return {"service": service, "upstream": upstream, "downstream": downstream}
    except Exception:
        return {"service": service, "upstream": [], "downstream": []}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    return (
        f"# HELP cases_opened_total Opened cases\n"
        f"# TYPE cases_opened_total counter\n"
        f'cases_opened_total {prom_metrics["cases_opened_total"]}\n'
        f"# HELP cases_correlated_total Correlated\n"
        f"# TYPE cases_correlated_total counter\n"
        f'cases_correlated_total {prom_metrics["cases_correlated_total"]}\n'
        f"# HELP cases_resolved_total Resolved\n"
        f"# TYPE cases_resolved_total counter\n"
        f'cases_resolved_total {prom_metrics["cases_resolved_total"]}\n'
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8102")))
