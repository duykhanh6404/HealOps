"""
Verifier — post-heal verification engine (Capstone Detect→Decide→Verify).

After actuator runs, re-check SLO metrics and emit:
    DONE | RETRY | ROLLBACK | ESCALATE
"""

import os
import json
import time
import logging
from datetime import datetime, timezone
from typing import Optional

import requests
import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("verifier")

app = FastAPI(title="HealOps Verifier", version="2.0.0")

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://lgtm:9090")
CASE_BOARD_URL = os.getenv("CASE_BOARD_URL", "http://case-board:8102")
HEAL_BRAIN_URL = os.getenv("HEAL_BRAIN_URL", "http://heal-brain:8103")
ERROR_VAULT_URL = os.getenv("ERROR_VAULT_URL", "http://error-vault:8106")
ERROR_SLO = float(os.getenv("VERIFY_ERROR_RATE_SLO", "0.08"))
LATENCY_SLO = float(os.getenv("VERIFY_LATENCY_P99_SLO", "2.0"))
SETTLE_SECONDS = int(os.getenv("VERIFY_SETTLE_SECONDS", "8"))
MAX_RETRIES = int(os.getenv("VERIFY_MAX_RETRIES", "2"))

history = []
retry_counts = {}

prom_metrics = {
    "verify_total": 0,
    "verify_done": 0,
    "verify_retry": 0,
    "verify_rollback": 0,
    "verify_escalate": 0,
}


class VerifyRequest(BaseModel):
    case_id: str
    service: str
    proposal_id: str = ""
    action: str = ""
    force_settle: bool = True


def query_error_rate(service: str) -> float:
    try:
        q = (
            f'rate(http_server_request_duration_seconds_count{{'
            f'service_name="{service}",http_response_status_code=~"5.."}}[1m])'
        )
        r = requests.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": q}, timeout=5)
        results = r.json().get("data", {}).get("result", [])
        return float(results[0]["value"][1]) if results else 0.0
    except Exception:
        return 0.0


def query_latency_p99(service: str) -> float:
    try:
        q = (
            f'histogram_quantile(0.99, rate(http_server_request_duration_seconds_bucket{{'
            f'service_name="{service}"}}[1m]))'
        )
        r = requests.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": q}, timeout=5)
        results = r.json().get("data", {}).get("result", [])
        return float(results[0]["value"][1]) if results else 0.0
    except Exception:
        return 0.0


def probe_health(service: str) -> bool:
    ports = {
        "triage-service": 8080,
        "appointment-service": 8081,
        "lab-service": 8082,
        "pharmacy-service": 8083,
        "billing-service": 8084,
        "imaging-service": 8085,
    }
    port = ports.get(service, 8080)
    try:
        r = requests.get(f"http://{service}:{port}/health", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


@app.get("/health")
def health():
    return {"status": "healthy", "service": "verifier", "platform": "healops"}


@app.post("/v1/verify")
def verify(req: VerifyRequest):
    """
    Capstone-style verification policy:
      healthy + under SLO → DONE
      unhealthy but retries left → RETRY (re-enter heal-brain)
      still broken after max retries → ESCALATE
      partial improvement but unstable → ROLLBACK advisory
    """
    prom_metrics["verify_total"] += 1
    if req.force_settle:
        time.sleep(SETTLE_SECONDS)

    error_rate = query_error_rate(req.service)
    latency = query_latency_p99(req.service)
    healthy = probe_health(req.service)
    retries = retry_counts.get(req.case_id, 0)

    slo_ok = error_rate <= ERROR_SLO and (latency == 0 or latency <= LATENCY_SLO)

    if healthy and slo_ok:
        next_action = "DONE"
        reason = (
            f"Post-heal OK: health=up error_rate={error_rate:.4f}≤{ERROR_SLO} "
            f"latency_p99={latency:.3f}s"
        )
        prom_metrics["verify_done"] += 1
        case_status = "resolved"
    elif retries < MAX_RETRIES and not slo_ok:
        next_action = "RETRY"
        reason = (
            f"Still above SLO (error={error_rate:.4f}, lat={latency:.3f}); "
            f"retry {retries + 1}/{MAX_RETRIES}"
        )
        prom_metrics["verify_retry"] += 1
        retry_counts[req.case_id] = retries + 1
        case_status = "healing"
        # Re-enter decide loop
        try:
            requests.post(
                f"{HEAL_BRAIN_URL}/v1/decide",
                json={
                    "case_id": req.case_id,
                    "service": req.service,
                    "confidence": {"score": 70},
                    "explanation": f"Verifier RETRY: {reason}",
                    "detectors": ["verifier"],
                },
                timeout=5,
            )
        except Exception as e:
            logger.warning(f"Retry decide failed: {e}")
    elif not healthy:
        next_action = "ESCALATE"
        reason = f"Service health probe failed for {req.service}"
        prom_metrics["verify_escalate"] += 1
        case_status = "escalated"
    else:
        next_action = "ROLLBACK"
        reason = (
            f"Unstable recovery — error_rate={error_rate:.4f} latency={latency:.3f}; "
            "advise rollback of last change"
        )
        prom_metrics["verify_rollback"] += 1
        case_status = "escalated"

    result = {
        "case_id": req.case_id,
        "service": req.service,
        "proposal_id": req.proposal_id,
        "next_action": next_action,
        "reason": reason,
        "metrics": {
            "error_rate": error_rate,
            "latency_p99": latency,
            "healthy": healthy,
            "error_slo": ERROR_SLO,
            "latency_slo": LATENCY_SLO,
        },
        "retry_count": retry_counts.get(req.case_id, 0),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    history.append(result)
    logger.info(f"[VERIFY] {req.case_id} → {next_action}: {reason}")

    try:
        patch = {
            "verification": result,
            "status": case_status,
        }
        if next_action == "DONE":
            patch["resolved_at"] = datetime.now(timezone.utc).isoformat()
        requests.patch(f"{CASE_BOARD_URL}/cases/{req.case_id}", json=patch, timeout=5)
    except Exception as e:
        logger.warning(f"Case patch failed: {e}")

    # Archive failed / incomplete heals for offline model upgrade (no online learn)
    if next_action in ("ESCALATE", "ROLLBACK", "RETRY"):
        try:
            requests.post(
                f"{ERROR_VAULT_URL}/v1/misdiagnoses",
                json={
                    "case_id": req.case_id,
                    "service": req.service,
                    "category": "failed_heal" if next_action != "RETRY" else "other",
                    "summary": f"Verifier {next_action}: {reason}",
                    "verification": result,
                    "reviewer": "verifier",
                },
                timeout=5,
            )
        except Exception:
            pass

    return result


@app.get("/v1/history")
def get_history(limit: int = 20):
    return {"count": len(history), "results": history[-limit:]}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = []
    for k, v in prom_metrics.items():
        lines.append(f"# TYPE {k} counter")
        lines.append(f"{k} {v}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8105")))
