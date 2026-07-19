"""
Actuator — risk-gated clinical remediation proposals.
High-risk actions need human approval. After execute → notify Verifier.
"""

import os
import json
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional

import requests
import uvicorn
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("actuator")

app = FastAPI(title="HealOps Actuator", version="2.0.0")

CASE_BOARD_URL = os.getenv("CASE_BOARD_URL", "http://case-board:8102")
VERIFIER_URL = os.getenv("VERIFIER_URL", "http://verifier:8105")
ERROR_VAULT_URL = os.getenv("ERROR_VAULT_URL", "http://error-vault:8106")
REMEDIATION_API_KEY = os.getenv("REMEDIATION_API_KEY", "")

# Service chaos endpoints by name
SERVICE_PORTS = {
    "triage-service": 8080,
    "appointment-service": 8081,
    "lab-service": 8082,
    "pharmacy-service": 8083,
    "billing-service": 8084,
    "imaging-service": 8085,
}

HIGH_RISK = {"RESTART_DEPLOYMENT", "SCALE_REPLICAS", "PATCH_MEMORY_LIMIT", "ROLLOUT_UNDO"}
proposals = {}

prom_metrics = {
    "proposals_total": 0,
    "approvals_total": 0,
    "executions_total": 0,
    "rejections_total": 0,
}


class ProposeRequest(BaseModel):
    case_id: str
    service: str
    confidence: float = 0.0
    explanation: str = ""
    rca: dict = {}


class ApproveRequest(BaseModel):
    proposal_id: str
    approved_by: str = "oncall"


def _check_key(x_api_key: Optional[str]):
    if REMEDIATION_API_KEY and x_api_key != REMEDIATION_API_KEY:
        raise HTTPException(401, "Invalid or missing API key")


@app.get("/health")
def health():
    return {"status": "healthy", "service": "actuator", "platform": "healops"}


@app.post("/propose")
def propose(req: ProposeRequest):
    proposal_id = f"ACT-{uuid.uuid4().hex[:8].upper()}"
    rca = req.rca or {}
    action = rca.get("suggested_action", "CLEAR_CHAOS")
    # Prefer clearing injected chaos for demo safety unless high conf restart
    if action not in HIGH_RISK and "clear" not in action.lower():
        if req.confidence < 90:
            action = "CLEAR_CHAOS"
    runbook = rca.get("runbook", "DefaultClinicalRecovery")
    is_high = action in HIGH_RISK
    target = rca.get("root_service") or req.service

    proposal = {
        "proposal_id": proposal_id,
        "case_id": req.case_id,
        "service": target,
        "reported_service": req.service,
        "action": action,
        "runbook": runbook,
        "is_high_risk": is_high,
        "status": "pending_approval" if is_high else "auto_approved",
        "rca_summary": rca.get("root_cause", ""),
        "confidence": req.confidence,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    proposals[proposal_id] = proposal
    prom_metrics["proposals_total"] += 1

    if not is_high:
        _execute_internal(proposal)
    else:
        logger.info(f"[PENDING] {proposal_id} {action} on {target}")

    try:
        requests.patch(
            f"{CASE_BOARD_URL}/cases/{req.case_id}",
            json={"remediation": proposal},
            timeout=5,
        )
    except Exception:
        pass
    return proposal


@app.get("/proposals")
def list_proposals():
    return {"proposals": list(proposals.values())}


@app.post("/approve")
def approve(req: ApproveRequest, x_api_key: Optional[str] = Header(None)):
    _check_key(x_api_key)
    p = proposals.get(req.proposal_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    if p["status"] not in ("pending_approval", "auto_approved"):
        raise HTTPException(400, f"Cannot approve status={p['status']}")
    p["status"] = "approved"
    p["approved_by"] = req.approved_by
    p["approved_at"] = datetime.now(timezone.utc).isoformat()
    prom_metrics["approvals_total"] += 1
    return _execute_internal(p)


@app.post("/reject")
def reject(req: ApproveRequest, x_api_key: Optional[str] = Header(None)):
    _check_key(x_api_key)
    p = proposals.get(req.proposal_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    p["status"] = "rejected"
    p["rejected_by"] = req.approved_by
    prom_metrics["rejections_total"] += 1
    return p


@app.post("/execute")
def execute(req: ApproveRequest, x_api_key: Optional[str] = Header(None)):
    _check_key(x_api_key)
    p = proposals.get(req.proposal_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    if p["status"] not in ("approved", "auto_approved", "executed"):
        raise HTTPException(400, "Approve high-risk proposals first")
    return _execute_internal(p)


def _execute_internal(proposal: dict) -> dict:
    service = proposal["service"]
    action = proposal["action"]
    result = {"ok": False, "detail": ""}

    try:
        if action in ("CLEAR_CHAOS", "RESET_FAULT", "CLEAR_FAULT"):
            port = SERVICE_PORTS.get(service, 8080)
            url = f"http://{service}:{port}/chaos/reset"
            r = requests.post(url, timeout=5)
            result = {"ok": r.status_code < 300, "detail": r.text[:200]}
        elif action in HIGH_RISK:
            # Demo-safe: clear chaos as stand-in for restart/scale
            port = SERVICE_PORTS.get(service, 8080)
            r = requests.post(f"http://{service}:{port}/chaos/reset", timeout=5)
            result = {
                "ok": r.status_code < 300,
                "detail": f"Simulated {action}: chaos reset on {service}",
                "simulated": True,
            }
        else:
            port = SERVICE_PORTS.get(service, 8080)
            r = requests.post(f"http://{service}:{port}/chaos/reset", timeout=5)
            result = {"ok": r.status_code < 300, "detail": r.text[:200]}
    except Exception as e:
        result = {"ok": False, "detail": str(e)}

    proposal["status"] = "executed" if result["ok"] else "execute_failed"
    proposal["executed_at"] = datetime.now(timezone.utc).isoformat()
    proposal["execute_result"] = result
    if result["ok"]:
        prom_metrics["executions_total"] += 1
    logger.info(f"[EXECUTE] {proposal['proposal_id']} {action} → {result}")

    try:
        requests.patch(
            f"{CASE_BOARD_URL}/cases/{proposal['case_id']}",
            json={"remediation": proposal, "status": "healing"},
            timeout=5,
        )
    except Exception:
        pass

    # Closed loop: always ask Verifier after actuate
    try:
        requests.post(
            f"{VERIFIER_URL}/v1/verify",
            json={
                "case_id": proposal["case_id"],
                "service": service,
                "proposal_id": proposal["proposal_id"],
                "action": action,
            },
            timeout=8,
        )
    except Exception as e:
        logger.warning(f"Verifier notify failed: {e}")

    return proposal


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = []
    for k, v in prom_metrics.items():
        lines.append(f"# TYPE {k} counter")
        lines.append(f"{k} {v}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8104")))
