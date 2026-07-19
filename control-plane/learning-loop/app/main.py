"""
Learning Loop — merged feedback + engine QA (single service).

Records verify outcomes, on-call thumbs, precision/FP estimates,
and advisory tuning tips (never auto-applied).
"""

import os
import json
import logging
from datetime import datetime, timezone
from typing import Optional
from collections import deque

import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("learning-loop")

app = FastAPI(title="HealOps Learning Loop", version="2.0.0")

records = deque(maxlen=2000)
thumbs = deque(maxlen=1000)

prom_metrics = {
    "records_total": 0,
    "thumbs_up": 0,
    "thumbs_down": 0,
    "verify_done": 0,
    "verify_fail": 0,
}


class RecordRequest(BaseModel):
    case_id: str
    service: str
    outcome: str
    verification: dict = {}


class FeedbackRequest(BaseModel):
    case_id: str
    rating: str  # up | down
    comment: str = ""
    reviewer: str = "oncall"


@app.get("/health")
def health():
    return {"status": "healthy", "service": "learning-loop", "platform": "healops"}


@app.post("/v1/record")
def record(req: RecordRequest):
    entry = {
        "case_id": req.case_id,
        "service": req.service,
        "outcome": req.outcome,
        "verification": req.verification,
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    records.append(entry)
    prom_metrics["records_total"] += 1
    if req.outcome == "DONE":
        prom_metrics["verify_done"] += 1
    else:
        prom_metrics["verify_fail"] += 1
    return {"status": "recorded"}


@app.post("/v1/feedback")
def feedback(req: FeedbackRequest):
    entry = {
        "case_id": req.case_id,
        "rating": req.rating,
        "comment": req.comment,
        "reviewer": req.reviewer,
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    thumbs.append(entry)
    if req.rating == "up":
        prom_metrics["thumbs_up"] += 1
    else:
        prom_metrics["thumbs_down"] += 1
    return {"status": "ok", "entry": entry}


@app.get("/v1/qa/metrics")
def qa_metrics():
    total_fb = prom_metrics["thumbs_up"] + prom_metrics["thumbs_down"]
    positive_rate = (
        prom_metrics["thumbs_up"] / total_fb if total_fb else None
    )
    total_v = prom_metrics["verify_done"] + prom_metrics["verify_fail"]
    heal_success = (
        prom_metrics["verify_done"] / total_v if total_v else None
    )
    return {
        "feedback_positive_rate": positive_rate,
        "heal_success_rate": heal_success,
        "thumbs_up": prom_metrics["thumbs_up"],
        "thumbs_down": prom_metrics["thumbs_down"],
        "verify_done": prom_metrics["verify_done"],
        "verify_fail": prom_metrics["verify_fail"],
        "records_total": prom_metrics["records_total"],
        "false_positive_estimate": prom_metrics["thumbs_down"],
    }


@app.get("/v1/qa/tuning/report")
def tuning_report():
    """Advisory only — never auto-applied."""
    m = qa_metrics()
    tips = []
    if m["heal_success_rate"] is not None and m["heal_success_rate"] < 0.6:
        tips.append("Lower DECISION_HIGH_CONFIDENCE or widen VERIFY settle window")
    if m["feedback_positive_rate"] is not None and m["feedback_positive_rate"] < 0.5:
        tips.append("Review RCA patterns for clinical fault synonyms (ehr_timeout, lab_analyzer)")
    if m["false_positive_estimate"] > 5:
        tips.append("Raise ZSCORE_THRESHOLD or BOCPD_THRESHOLD to cut false pulses")
    if not tips:
        tips.append("No urgent tuning; keep SLO-based verifier as safety gate")
    return {
        "advisory": True,
        "auto_apply": False,
        "metrics": m,
        "tips": tips,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/v1/records")
def list_records(limit: int = 50):
    return {"records": list(records)[-limit:]}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = []
    for k, v in prom_metrics.items():
        lines.append(f"# TYPE {k} counter")
        lines.append(f"{k} {v}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8106")))
