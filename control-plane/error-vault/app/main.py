"""
Error Vault — offline misdiagnosis store + quality metrics.

No online learning / auto-tune (cost & safety).
Stores wrong diagnoses, false positives, failed heals for offline model upgrade.
Computes precision / recall / F1 from labeled outcomes (human or offline eval).
"""

import os
import json
import uuid
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Optional
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("error-vault")

app = FastAPI(title="HealOps Error Vault", version="2.1.0")

DB_PATH = os.getenv("DB_PATH", "/app/data/error_vault.db")
SEED_PATH = os.getenv("SEED_PATH", "/app/data/seed_labels.json")
SEED_ON_START = os.getenv("SEED_ON_START", "true").lower() in ("1", "true", "yes")

prom_metrics = {
    "misdiagnoses_total": 0,
    "labels_total": 0,
    "exports_total": 0,
}


class MisdiagnosisRequest(BaseModel):
    case_id: str = ""
    service: str = ""
    category: str = "wrong_rca"  # wrong_rca | false_positive | failed_heal | bad_action | other
    summary: str = ""
    predicted_root_cause: str = ""
    actual_root_cause: str = ""
    decision: dict = {}
    rca: dict = {}
    verification: dict = {}
    evidence: dict = {}
    reviewer: str = "oncall"
    notes: str = ""


class LabelRequest(BaseModel):
    """
    Label an engine outcome for offline quality metrics.
    outcome:
      tp — true positive (real fault, correctly handled)
      fp — false positive (no real fault / wrong alert)
      fn — false negative (missed real fault)
      tn — true negative (quiet period correctly silent)
      wrong_rca — real fault but wrong root cause (counts as partial miss for RCA)
    """
    case_id: str = ""
    service: str = ""
    outcome: str = Field(..., pattern="^(tp|fp|fn|tn|wrong_rca)$")
    predicted: str = ""
    ground_truth: str = ""
    scenario_id: str = ""
    notes: str = ""
    source: str = "human"  # human | offline_eval | seed


def get_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS misdiagnoses (
            id TEXT PRIMARY KEY,
            case_id TEXT,
            service TEXT,
            category TEXT,
            summary TEXT,
            predicted_root_cause TEXT,
            actual_root_cause TEXT,
            payload TEXT,
            reviewer TEXT,
            notes TEXT,
            created_at TEXT NOT NULL,
            used_for_training INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS labels (
            id TEXT PRIMARY KEY,
            case_id TEXT,
            service TEXT,
            outcome TEXT NOT NULL,
            predicted TEXT,
            ground_truth TEXT,
            scenario_id TEXT,
            notes TEXT,
            source TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def compute_quality(conn) -> dict:
    """Confusion-matrix style metrics from labeled outcomes."""
    rows = conn.execute("SELECT outcome, COUNT(*) AS n FROM labels GROUP BY outcome").fetchall()
    counts = {r["outcome"]: r["n"] for r in rows}
    tp = counts.get("tp", 0)
    fp = counts.get("fp", 0)
    fn = counts.get("fn", 0) + counts.get("wrong_rca", 0)  # wrong RCA treated as miss for RCA-aware recall
    tn = counts.get("tn", 0)
    wrong_rca = counts.get("wrong_rca", 0)

    # Detection-oriented: wrong_rca still found *something* → detection TP, RCA miss separate
    det_tp = tp + wrong_rca
    det_fp = fp
    det_fn = counts.get("fn", 0)
    det_tn = tn

    def _safe_div(a, b):
        return round(a / b, 4) if b else None

    precision = _safe_div(det_tp, det_tp + det_fp)
    recall = _safe_div(det_tp, det_tp + det_fn)
    f1 = None
    if precision is not None and recall is not None and (precision + recall) > 0:
        f1 = round(2 * precision * recall / (precision + recall), 4)
    specificity = _safe_div(det_tn, det_tn + det_fp)
    accuracy = _safe_div(det_tp + det_tn, det_tp + det_tn + det_fp + det_fn)

    # RCA accuracy among cases that had a real fault (tp + wrong_rca)
    rca_correct = tp
    rca_total = tp + wrong_rca
    rca_accuracy = _safe_div(rca_correct, rca_total)

    return {
        "online_learning": False,
        "auto_tune": False,
        "sample_size": sum(counts.values()),
        "confusion": {
            "tp": det_tp,
            "fp": det_fp,
            "fn": det_fn,
            "tn": det_tn,
            "wrong_rca": wrong_rca,
            "raw_counts": counts,
        },
        "metrics": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "specificity": specificity,
            "accuracy": accuracy,
            "rca_accuracy": rca_accuracy,
        },
        "definitions": {
            "precision": "TP / (TP + FP) — of raised pulses, how many were real faults",
            "recall": "TP / (TP + FN) — of real faults, how many we caught",
            "f1": "harmonic mean of precision & recall",
            "rca_accuracy": "TP_correct_rca / (TP_correct_rca + wrong_rca)",
        },
    }


def seed_if_empty():
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) AS n FROM labels").fetchone()["n"]
    if n > 0:
        conn.close()
        return
    seed_file = Path(SEED_PATH)
    # bundled seed next to app if volume empty
    candidates = [
        seed_file,
        Path("/app/seed_labels.json"),
        Path(__file__).resolve().parent.parent / "seed_labels.json",
        Path("/app/config/seed_labels.json"),
    ]
    data = None
    for p in candidates:
        if p.exists():
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            break
    if not data:
        # inline demo seed so vault never looks empty in interviews
        data = _default_seed()
    now = datetime.now(timezone.utc).isoformat()
    for item in data.get("labels", []):
        lid = f"LBL-{uuid.uuid4().hex[:8].upper()}"
        conn.execute(
            """INSERT INTO labels
               (id, case_id, service, outcome, predicted, ground_truth, scenario_id, notes, source, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                lid,
                item.get("case_id", ""),
                item.get("service", ""),
                item["outcome"],
                item.get("predicted", ""),
                item.get("ground_truth", ""),
                item.get("scenario_id", ""),
                item.get("notes", "seed"),
                item.get("source", "seed"),
                now,
            ),
        )
        prom_metrics["labels_total"] += 1
    for item in data.get("misdiagnoses", []):
        mid = f"ERR-{uuid.uuid4().hex[:10].upper()}"
        conn.execute(
            """INSERT INTO misdiagnoses
               (id, case_id, service, category, summary, predicted_root_cause,
                actual_root_cause, payload, reviewer, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                mid,
                item.get("case_id", ""),
                item.get("service", ""),
                item.get("category", "wrong_rca"),
                item.get("summary", ""),
                item.get("predicted_root_cause", ""),
                item.get("actual_root_cause", ""),
                json.dumps(item.get("payload", {})),
                item.get("reviewer", "seed"),
                item.get("notes", "seed"),
                now,
            ),
        )
        prom_metrics["misdiagnoses_total"] += 1
    conn.commit()
    conn.close()
    logger.info("Seeded error-vault demo labels/misdiagnoses")


def _default_seed() -> dict:
    return {
        "labels": [
            {"scenario_id": "S01", "service": "lab-service", "outcome": "tp", "predicted": "lab_analyzer", "ground_truth": "lab_analyzer"},
            {"scenario_id": "S02", "service": "lab-service", "outcome": "tp", "predicted": "lab_analyzer", "ground_truth": "lab_analyzer"},
            {"scenario_id": "S03", "service": "appointment-service", "outcome": "tp", "predicted": "slot_lock", "ground_truth": "slot_lock"},
            {"scenario_id": "S04", "service": "pharmacy-service", "outcome": "tp", "predicted": "formulary_sync", "ground_truth": "formulary_sync"},
            {"scenario_id": "S05", "service": "billing-service", "outcome": "tp", "predicted": "claim_timeout", "ground_truth": "claim_timeout"},
            {"scenario_id": "S06", "service": "imaging-service", "outcome": "tp", "predicted": "pacs_lag", "ground_truth": "pacs_lag"},
            {"scenario_id": "S07", "service": "triage-service", "outcome": "tp", "predicted": "ehr_timeout", "ground_truth": "ehr_timeout"},
            {"scenario_id": "S08", "service": "lab-service", "outcome": "wrong_rca", "predicted": "network_latency", "ground_truth": "lab_analyzer"},
            {"scenario_id": "S09", "service": "appointment-service", "outcome": "wrong_rca", "predicted": "db_pool", "ground_truth": "slot_lock"},
            {"scenario_id": "S10", "service": "pharmacy-service", "outcome": "fp", "predicted": "formulary_sync", "ground_truth": "none"},
            {"scenario_id": "S11", "service": "billing-service", "outcome": "fp", "predicted": "claim_timeout", "ground_truth": "none"},
            {"scenario_id": "S12", "service": "imaging-service", "outcome": "fn", "predicted": "none", "ground_truth": "pacs_lag"},
            {"scenario_id": "S13", "service": "lab-service", "outcome": "fn", "predicted": "none", "ground_truth": "lab_analyzer"},
            {"scenario_id": "S14", "service": "triage-service", "outcome": "tn", "predicted": "none", "ground_truth": "none"},
            {"scenario_id": "S15", "service": "appointment-service", "outcome": "tn", "predicted": "none", "ground_truth": "none"},
            {"scenario_id": "S16", "service": "pharmacy-service", "outcome": "tn", "predicted": "none", "ground_truth": "none"},
            {"scenario_id": "S17", "service": "lab-service", "outcome": "tp", "predicted": "db_pool", "ground_truth": "db_pool"},
            {"scenario_id": "S18", "service": "billing-service", "outcome": "tp", "predicted": "claim_timeout", "ground_truth": "claim_timeout"},
            {"scenario_id": "S19", "service": "imaging-service", "outcome": "tp", "predicted": "pacs_lag", "ground_truth": "pacs_lag"},
            {"scenario_id": "S20", "service": "appointment-service", "outcome": "fp", "predicted": "slot_lock", "ground_truth": "none"},
            {"scenario_id": "S21", "service": "triage-service", "outcome": "tp", "predicted": "ehr_timeout", "ground_truth": "ehr_timeout"},
            {"scenario_id": "S22", "service": "lab-service", "outcome": "tp", "predicted": "lab_analyzer", "ground_truth": "lab_analyzer"},
            {"scenario_id": "S23", "service": "pharmacy-service", "outcome": "wrong_rca", "predicted": "cache_miss", "ground_truth": "formulary_sync"},
            {"scenario_id": "S24", "service": "billing-service", "outcome": "tn", "predicted": "none", "ground_truth": "none"},
        ],
        "misdiagnoses": [
            {
                "case_id": "CASE-SEED01",
                "service": "lab-service",
                "category": "wrong_rca",
                "summary": "BOCPD flagged lab p99; RCA said network_latency but ground truth was analyzer queue",
                "predicted_root_cause": "network_latency",
                "actual_root_cause": "lab_analyzer",
                "notes": "export for offline BARO feature tuning",
            },
            {
                "case_id": "CASE-SEED02",
                "service": "billing-service",
                "category": "false_positive",
                "summary": "Pulse on claim latency during batch end-of-day — not a fault",
                "predicted_root_cause": "claim_timeout",
                "actual_root_cause": "none",
            },
            {
                "case_id": "CASE-SEED03",
                "service": "imaging-service",
                "category": "failed_heal",
                "summary": "CLEAR_CHAOS ran but PACS lag returned after 2m",
                "predicted_root_cause": "pacs_lag",
                "actual_root_cause": "pacs_lag",
            },
            {
                "case_id": "CASE-SEED04",
                "service": "appointment-service",
                "category": "wrong_rca",
                "summary": "BARO ranked pharmacy; true root was slot lock on appointment",
                "predicted_root_cause": "formulary_sync",
                "actual_root_cause": "slot_lock",
            },
            {
                "case_id": "CASE-SEED05",
                "service": "pharmacy-service",
                "category": "false_positive",
                "summary": "Threshold noise on error_rate during deploy canary",
                "predicted_root_cause": "formulary_sync",
                "actual_root_cause": "none",
            },
        ],
    }


@app.on_event("startup")
def startup():
    get_db().close()
    if SEED_ON_START:
        try:
            seed_if_empty()
        except Exception as e:
            logger.warning(f"seed failed: {e}")


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service": "error-vault",
        "platform": "healops",
        "mode": "offline_store_only",
        "online_learning": False,
    }


@app.post("/v1/misdiagnoses")
def store_misdiagnosis(req: MisdiagnosisRequest):
    mid = f"ERR-{uuid.uuid4().hex[:10].upper()}"
    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "decision": req.decision,
        "rca": req.rca,
        "verification": req.verification,
        "evidence": req.evidence,
    }
    conn = get_db()
    conn.execute(
        """INSERT INTO misdiagnoses
           (id, case_id, service, category, summary, predicted_root_cause,
            actual_root_cause, payload, reviewer, notes, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            mid, req.case_id, req.service, req.category, req.summary,
            req.predicted_root_cause, req.actual_root_cause, json.dumps(payload),
            req.reviewer, req.notes, now,
        ),
    )
    conn.commit()
    conn.close()
    prom_metrics["misdiagnoses_total"] += 1
    logger.info(f"[VAULT] {mid} case={req.case_id} cat={req.category}")
    return {
        "status": "stored",
        "id": mid,
        "online_learning": False,
        "hint": "Export JSONL offline to retrain — never auto-applied in prod path",
    }


@app.post("/v1/labels")
def add_label(req: LabelRequest):
    lid = f"LBL-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    conn.execute(
        """INSERT INTO labels
           (id, case_id, service, outcome, predicted, ground_truth, scenario_id, notes, source, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            lid, req.case_id, req.service, req.outcome, req.predicted,
            req.ground_truth, req.scenario_id, req.notes, req.source, now,
        ),
    )
    conn.commit()
    quality = compute_quality(conn)
    conn.close()
    prom_metrics["labels_total"] += 1
    return {"status": "labeled", "id": lid, "quality": quality["metrics"]}


@app.get("/v1/quality")
def quality():
    """Precision / recall / F1 from labeled set — display only, no auto-tune."""
    conn = get_db()
    q = compute_quality(conn)
    n_err = conn.execute("SELECT COUNT(*) AS n FROM misdiagnoses").fetchone()["n"]
    conn.close()
    q["misdiagnoses_archived"] = n_err
    return q


@app.get("/v1/misdiagnoses")
def list_misdiagnoses(
    limit: int = Query(50, ge=1, le=500),
    category: Optional[str] = None,
    unused_only: bool = False,
):
    conn = get_db()
    sql = "SELECT * FROM misdiagnoses"
    clauses, args = [], []
    if category:
        clauses.append("category = ?")
        args.append(category)
    if unused_only:
        clauses.append("used_for_training = 0")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    rows = conn.execute(sql, args).fetchall()
    conn.close()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["payload"] = json.loads(item.get("payload") or "{}")
        except Exception:
            pass
        out.append(item)
    return {"count": len(out), "misdiagnoses": out, "online_learning": False}


@app.get("/v1/labels")
def list_labels(limit: int = Query(100, ge=1, le=1000)):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM labels ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return {"count": len(rows), "labels": [dict(r) for r in rows]}


@app.get("/v1/stats")
def stats():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) AS n FROM misdiagnoses").fetchone()["n"]
    by_cat = conn.execute(
        "SELECT category, COUNT(*) AS n FROM misdiagnoses GROUP BY category"
    ).fetchall()
    unused = conn.execute(
        "SELECT COUNT(*) AS n FROM misdiagnoses WHERE used_for_training = 0"
    ).fetchone()["n"]
    quality = compute_quality(conn)
    conn.close()
    return {
        "total_misdiagnoses": total,
        "unused_for_training": unused,
        "by_category": {r["category"]: r["n"] for r in by_cat},
        "quality": quality,
        "online_learning": False,
        "auto_tune": False,
    }


@app.get("/v1/export")
def export_jsonl(unused_only: bool = True):
    conn = get_db()
    if unused_only:
        rows = conn.execute(
            "SELECT * FROM misdiagnoses WHERE used_for_training = 0 ORDER BY created_at"
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM misdiagnoses ORDER BY created_at").fetchall()
    conn.close()
    prom_metrics["exports_total"] += 1

    def gen():
        for r in rows:
            item = dict(r)
            try:
                item["payload"] = json.loads(item.get("payload") or "{}")
            except Exception:
                pass
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(
        gen(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": "attachment; filename=healops_misdiagnoses.jsonl"},
    )


@app.post("/v1/misdiagnoses/{mid}/mark-used")
def mark_used(mid: str):
    conn = get_db()
    cur = conn.execute(
        "UPDATE misdiagnoses SET used_for_training = 1 WHERE id = ?", (mid,)
    )
    conn.commit()
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(404, "Not found")
    conn.close()
    return {"status": "marked_used", "id": mid}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    conn = get_db()
    q = compute_quality(conn)
    conn.close()
    m = q["metrics"]
    c = q["confusion"]
    lines = [
        f"# TYPE misdiagnoses_total counter",
        f'misdiagnoses_total {prom_metrics["misdiagnoses_total"]}',
        f"# TYPE labels_total counter",
        f'labels_total {prom_metrics["labels_total"]}',
        f"# TYPE healops_precision gauge",
        f'healops_precision {m["precision"] if m["precision"] is not None else "NaN"}',
        f"# TYPE healops_recall gauge",
        f'healops_recall {m["recall"] if m["recall"] is not None else "NaN"}',
        f"# TYPE healops_f1 gauge",
        f'healops_f1 {m["f1"] if m["f1"] is not None else "NaN"}',
        f"# TYPE healops_rca_accuracy gauge",
        f'healops_rca_accuracy {m["rca_accuracy"] if m["rca_accuracy"] is not None else "NaN"}',
        f"# TYPE healops_tp gauge",
        f'healops_tp {c["tp"]}',
        f"# TYPE healops_fp gauge",
        f'healops_fp {c["fp"]}',
        f"# TYPE healops_fn gauge",
        f'healops_fn {c["fn"]}',
        f"# TYPE healops_tn gauge",
        f'healops_tn {c["tn"]}',
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8106")))
