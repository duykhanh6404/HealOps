"""
Heal-Brain — unified Decide + RCA (single control plane).

HealOps keeps policy + topology RCA + optional LLM in one brain.

API style mirrors Capstone detect_decide_verify contracts:
  POST /v1/decide   — route + optional RCA
  POST /v1/analyze  — force RCA
"""

import os
import json
import logging
from datetime import datetime, timezone
from typing import Optional

import yaml
import requests
import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("heal-brain")

app = FastAPI(title="HealOps Heal-Brain", version="2.0.0")

HIGH_CONF = int(os.getenv("DECISION_HIGH_CONFIDENCE", "80"))
MEDIUM_CONF = int(os.getenv("DECISION_MEDIUM_CONFIDENCE", "55"))
MAX_ITERATIONS = int(os.getenv("DECISION_MAX_ITERATIONS", "3"))
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://lgtm:9090")
CASE_BOARD_URL = os.getenv("CASE_BOARD_URL", "http://case-board:8102")
ACTUATOR_URL = os.getenv("ACTUATOR_URL", "http://actuator:8104")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none")
BARO_TOP_K = int(os.getenv("BARO_TOP_K", "3"))

iteration_counts = {}
prom_metrics = {
    "decisions_total": 0,
    "decisions_actuate": 0,
    "decisions_rca": 0,
    "decisions_escalate": 0,
    "rca_rule_based": 0,
    "rca_llm_based": 0,
}

RCA_PATTERNS = {}
SERVICE_TOPOLOGY = {}


def load_config():
    global RCA_PATTERNS, SERVICE_TOPOLOGY
    try:
        p = os.getenv("RCA_PATTERNS_PATH", "/app/config/rca_patterns.yaml")
        if os.path.exists(p):
            with open(p) as f:
                RCA_PATTERNS = yaml.safe_load(f).get("patterns", {})
            logger.info(f"Loaded {len(RCA_PATTERNS)} RCA patterns")
    except Exception as e:
        logger.warning(f"patterns: {e}")
    try:
        p = os.getenv("TOPOLOGY_PATH", "/app/config/service_topology.yaml")
        if os.path.exists(p):
            with open(p) as f:
                SERVICE_TOPOLOGY = yaml.safe_load(f).get("services", {})
            logger.info(f"Loaded topology {len(SERVICE_TOPOLOGY)} services")
    except Exception as e:
        logger.warning(f"topology: {e}")


@app.on_event("startup")
def startup():
    load_config()


class DecideRequest(BaseModel):
    case_id: str
    service: str
    confidence: dict = {}
    explanation: str = ""
    metrics_snapshot: dict = {}
    detectors: list = []


class AnalyzeRequest(BaseModel):
    case_id: str
    service: str
    confidence: float = 0.0
    explanation: str = ""


def gather_evidence(service: str) -> dict:
    evidence = {"metrics": [], "topology": {}, "baro_ranking": []}
    cfg = SERVICE_TOPOLOGY.get(service, {})
    downstream = cfg.get("dependencies", [])
    upstream = [s for s, c in SERVICE_TOPOLOGY.items() if service in c.get("dependencies", [])]
    evidence["topology"] = {
        "service": service,
        "upstream": upstream,
        "downstream": downstream,
        "clinical_tier": cfg.get("tier", "unknown"),
    }

    candidates = [service] + downstream + upstream
    scores = []
    for svc in candidates:
        try:
            q = (
                f'rate(http_server_request_duration_seconds_count{{'
                f'service_name="{svc}",http_response_status_code=~"5.."}}[5m])'
            )
            resp = requests.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": q}, timeout=3)
            val = 0.0
            if resp.status_code == 200:
                results = resp.json().get("data", {}).get("result", [])
                if results:
                    val = float(results[0]["value"][1])
            scores.append({"service": svc, "error_rate": val, "baro_score": val})
            evidence["metrics"].append({"name": f"{svc}_error_rate", "value": val})
        except Exception:
            scores.append({"service": svc, "error_rate": 0.0, "baro_score": 0.0})

    # BARO-inspired ranking: highest error contribution among topology neighbors
    scores.sort(key=lambda x: x["baro_score"], reverse=True)
    evidence["baro_ranking"] = scores[:BARO_TOP_K]
    return evidence


def rule_based_rca(service: str, explanation: str, evidence: dict) -> dict:
    text = (explanation or "").lower()
    matched = None
    for name, pattern in RCA_PATTERNS.items():
        if name == "default":
            continue
        synonyms = [s.lower() for s in pattern.get("synonyms", [])]
        faults = [s.lower() for s in pattern.get("fault_types", [])]
        if any(s in text for s in synonyms + faults):
            matched = (name, pattern)
            break
    if not matched:
        matched = ("default", RCA_PATTERNS.get("default", {
            "root_cause_template": "Anomaly on {service} — low evidence",
            "suggested_action": "CLEAR_CHAOS",
            "runbook": "DefaultClinicalRecovery",
            "severity": "low",
        }))

    name, pattern = matched
    root = pattern.get("root_cause_template", "Issue on {service}").format(service=service)

    # Prefer BARO top service if different from reported service
    baro = evidence.get("baro_ranking") or []
    root_service = service
    if baro and baro[0]["baro_score"] > 0 and baro[0]["service"] != service:
        if baro[0]["baro_score"] >= (next((b["baro_score"] for b in baro if b["service"] == service), 0) or 0):
            root_service = baro[0]["service"]
            root = f"{root} | BARO points to neighbor {root_service} (error_rate={baro[0]['baro_score']:.4f})"

    return {
        "method": "rule_baro",
        "pattern": name,
        "root_cause": root,
        "root_service": root_service,
        "suggested_action": pattern.get("suggested_action", "CLEAR_CHAOS"),
        "runbook": pattern.get("runbook", "DefaultClinicalRecovery"),
        "severity": pattern.get("severity", "medium"),
        "evidence_summary": {
            "topology": evidence.get("topology"),
            "baro_top_k": baro,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def optional_llm_rca(service: str, explanation: str, evidence: dict) -> Optional[dict]:
    if LLM_PROVIDER in ("", "none", "null"):
        return None
    # Portfolio-safe stub: structured prompt path without hard dependency
    # Real keys enable extension; rules always work.
    logger.info(f"LLM provider={LLM_PROVIDER} configured — using grounded rule pack for demo safety")
    return None


def run_rca(case_id: str, service: str, explanation: str, confidence: float = 0) -> dict:
    evidence = gather_evidence(service)
    llm = optional_llm_rca(service, explanation, evidence)
    if llm:
        prom_metrics["rca_llm_based"] += 1
        result = llm
    else:
        prom_metrics["rca_rule_based"] += 1
        result = rule_based_rca(service, explanation, evidence)
    result["case_id"] = case_id
    result["confidence"] = confidence

    try:
        requests.patch(
            f"{CASE_BOARD_URL}/cases/{case_id}",
            json={"rca_result": result, "status": "analyzing"},
            timeout=5,
        )
    except Exception as e:
        logger.warning(f"Case update RCA failed: {e}")
    return result


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service": "heal-brain",
        "platform": "healops",
        "bands": {"high": HIGH_CONF, "medium": MEDIUM_CONF},
    }


@app.get("/v1/decision-table")
def decision_table():
    return {
        "platform": "healops",
        "loop": "detect → decide → actuate → verify",
        "bands": [
            {"min": HIGH_CONF, "max": 100, "action": "actuate_gated", "note": "known pattern → propose only"},
            {"min": MEDIUM_CONF, "max": HIGH_CONF - 1, "action": "rca_then_actuate", "note": "BARO + rules/LLM"},
            {"min": 0, "max": MEDIUM_CONF - 1, "action": "escalate", "note": "on-call / safety"},
        ],
        "max_iterations": MAX_ITERATIONS,
        "verify_required": True,
    }


@app.post("/v1/decide")
def decide(req: DecideRequest):
    """
    Unified decide path:
      conf ≥ high → gated actuate (no force execute)
      medium band → RCA then actuate proposal
      low → escalate
    """
    score = float(req.confidence.get("score", 0))
    case_id = req.case_id
    service = req.service
    iters = iteration_counts.get(case_id, 0) + 1
    iteration_counts[case_id] = iters
    prom_metrics["decisions_total"] += 1

    if iters > MAX_ITERATIONS:
        decision = {
            "action": "escalate",
            "reason": f"Max decide iterations ({MAX_ITERATIONS}) — hand off clinical on-call",
            "confidence_score": score,
            "iteration": iters,
        }
        prom_metrics["decisions_escalate"] += 1
        rca = None
    elif score >= HIGH_CONF:
        # Still run lightweight RCA for runbook mapping
        rca = run_rca(case_id, service, req.explanation, score)
        decision = {
            "action": "actuate_gated",
            "reason": f"High confidence ({score}) + pattern — propose gated remediation",
            "confidence_score": score,
            "iteration": iters,
            "detectors": req.detectors,
        }
        prom_metrics["decisions_actuate"] += 1
        _propose(case_id, service, score, req.explanation, rca)
    elif score >= MEDIUM_CONF:
        rca = run_rca(case_id, service, req.explanation, score)
        decision = {
            "action": "rca_then_actuate",
            "reason": f"Medium confidence ({score}) — BARO/topology RCA then propose",
            "confidence_score": score,
            "iteration": iters,
        }
        prom_metrics["decisions_rca"] += 1
        _propose(case_id, service, score, req.explanation, rca)
    else:
        decision = {
            "action": "escalate",
            "reason": f"Low confidence ({score} < {MEDIUM_CONF}) — do not auto-heal",
            "confidence_score": score,
            "iteration": iters,
        }
        prom_metrics["decisions_escalate"] += 1
        rca = None

    try:
        requests.patch(
            f"{CASE_BOARD_URL}/cases/{case_id}",
            json={"decision": decision, "status": "escalated" if decision["action"] == "escalate" else "healing"},
            timeout=5,
        )
    except Exception as e:
        logger.warning(f"Case decision patch failed: {e}")

    return {"decision": decision, "rca": rca}


@app.post("/v1/analyze")
def analyze(req: AnalyzeRequest):
    return run_rca(req.case_id, req.service, req.explanation, req.confidence)


@app.post("/decide")
def decide_alias(req: DecideRequest):
    return decide(req)


def _propose(case_id, service, score, explanation, rca):
    try:
        requests.post(
            f"{ACTUATOR_URL}/propose",
            json={
                "case_id": case_id,
                "service": service,
                "confidence": score,
                "explanation": explanation,
                "rca": rca or {},
            },
            timeout=5,
        )
    except Exception as e:
        logger.warning(f"Actuator propose failed: {e}")


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = []
    for k, v in prom_metrics.items():
        lines.append(f"# TYPE {k} counter")
        lines.append(f"{k} {v}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8103")))
