"""
Pulse Detector — BOCPD-inspired change-point detection + EWMA + thresholds.
Publishes to Redis Stream healops:pulses.
"""

import os
import json
import time
import math
import logging
import threading
from datetime import datetime, timezone
from collections import deque

import redis
import requests
import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("pulse-detector")

app = FastAPI(title="HealOps Pulse Detector", version="2.0.0")

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://lgtm:9090")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
DETECTION_INTERVAL = int(os.getenv("DETECTION_INTERVAL_SECONDS", "15"))
ZSCORE_THRESHOLD = float(os.getenv("ZSCORE_THRESHOLD", "2.5"))
ERROR_RATE_THRESHOLD = float(os.getenv("ERROR_RATE_THRESHOLD", "0.12"))
EWMA_ALPHA = float(os.getenv("EWMA_ALPHA", "0.25"))
BOCPD_HAZARD = float(os.getenv("BOCPD_HAZARD", "50"))  # expected run length
BOCPD_THRESHOLD = float(os.getenv("BOCPD_THRESHOLD", "0.55"))
PULSE_STREAM = os.getenv("PULSE_STREAM", "healops:pulses")

SERVICES = [
    "triage-service",
    "appointment-service",
    "lab-service",
    "pharmacy-service",
    "billing-service",
    "imaging-service",
]

CONF_W = {
    "metrics": float(os.getenv("CONFIDENCE_WEIGHT_METRICS", "0.45")),
    "traces": float(os.getenv("CONFIDENCE_WEIGHT_TRACES", "0.25")),
    "logs": float(os.getenv("CONFIDENCE_WEIGHT_LOGS", "0.20")),
    "events": float(os.getenv("CONFIDENCE_WEIGHT_EVENTS", "0.10")),
}

redis_client = None
ewma_state = {}
# BOCPD run-length posterior (simplified scalar version per series)
bocpd_state = {}
pulse_history = deque(maxlen=500)

prom_metrics = {
    "pulses_detected_total": 0,
    "detection_cycles_total": 0,
    "detection_errors_total": 0,
}


def get_redis():
    global redis_client
    if redis_client is None:
        try:
            redis_client = redis.from_url(REDIS_URL, decode_responses=True)
            redis_client.ping()
        except Exception as e:
            logger.warning(f"Redis unavailable: {e}")
            redis_client = None
    return redis_client


def query_prometheus(query: str) -> list:
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=5
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "success":
            return data.get("data", {}).get("result", [])
    except Exception as e:
        logger.debug(f"PromQL failed: {e}")
    return []


def get_service_metrics(service: str) -> dict:
    metrics = {}
    results = query_prometheus(
        f'rate(http_server_request_duration_seconds_count{{service_name="{service}",http_response_status_code=~"5.."}}[1m])'
    )
    metrics["error_rate"] = float(results[0]["value"][1]) if results else 0.0

    results = query_prometheus(
        f'rate(http_server_request_duration_seconds_count{{service_name="{service}"}}[1m])'
    )
    metrics["request_rate"] = float(results[0]["value"][1]) if results else 0.0

    results = query_prometheus(
        f'histogram_quantile(0.99, rate(http_server_request_duration_seconds_bucket{{service_name="{service}"}}[1m]))'
    )
    metrics["latency_p99"] = float(results[0]["value"][1]) if results else 0.0
    return metrics


def detect_ewma_zscore(service: str, metric_name: str, value: float):
    key = f"{service}:{metric_name}"
    if key not in ewma_state:
        ewma_state[key] = {"ewma": value, "ewma_sq": value ** 2, "count": 0}
        return None

    state = ewma_state[key]
    state["count"] += 1
    old_ewma, old_sq = state["ewma"], state["ewma_sq"]
    new_ewma = EWMA_ALPHA * value + (1 - EWMA_ALPHA) * old_ewma
    new_sq = EWMA_ALPHA * (value ** 2) + (1 - EWMA_ALPHA) * old_sq
    variance = max(new_sq - new_ewma ** 2, 0)
    std = variance ** 0.5
    z_score = abs(value - new_ewma) / std if std > 1e-8 else 0.0
    state["ewma"], state["ewma_sq"] = new_ewma, new_sq

    if z_score > ZSCORE_THRESHOLD and state["count"] > 5:
        return {
            "detector": "ewma_zscore",
            "metric": metric_name,
            "value": round(value, 4),
            "z_score": round(z_score, 2),
            "ewma_baseline": round(new_ewma, 4),
            "explanation": (
                f"[ewma_zscore] {metric_name}={value:.4f} is {z_score:.2f}σ "
                f"above EWMA {new_ewma:.4f}"
            ),
        }
    return None


def detect_bocpd(service: str, metric_name: str, value: float):
    """
    Lightweight BOCPD-style change-point detector (Capstone heritage).
    Tracks predictive residual; hazard rate H = 1/BOCPD_HAZARD.
    Emits when change-point probability exceeds BOCPD_THRESHOLD.
    """
    key = f"{service}:{metric_name}"
    H = 1.0 / max(BOCPD_HAZARD, 1.0)

    if key not in bocpd_state:
        bocpd_state[key] = {
            "mean": value,
            "var": 1e-3,
            "run_length": 1.0,
            "cp_prob": 0.0,
            "count": 0,
        }
        return None

    st = bocpd_state[key]
    st["count"] += 1
    # Predictive residual under current run model
    pred_std = max(math.sqrt(st["var"]), 1e-4)
    residual = abs(value - st["mean"]) / pred_std
    # Growth probability of run length vs hazard
    growth = math.exp(-0.5 * residual ** 2) * (1.0 - H)
    change = H
    total = growth + change
    cp_prob = change / total if total > 0 else 0.0
    st["cp_prob"] = cp_prob

    # Online mean/var update (or reset on change)
    if cp_prob > BOCPD_THRESHOLD and st["count"] > 8:
        explanation = (
            f"[bocpd] change-point on {metric_name} value={value:.4f} "
            f"cp_prob={cp_prob:.2f} residual={residual:.2f}σ hazard={BOCPD_HAZARD}"
        )
        # Soft reset run model
        st["mean"] = value
        st["var"] = max(st["var"] * 0.5, 1e-3)
        st["run_length"] = 1.0
        return {
            "detector": "bocpd",
            "metric": metric_name,
            "value": round(value, 4),
            "cp_prob": round(cp_prob, 3),
            "residual_sigma": round(residual, 2),
            "explanation": explanation,
        }

    # Update run statistics
    n = st["run_length"]
    delta = value - st["mean"]
    st["mean"] += delta / (n + 1)
    st["var"] = (st["var"] * n + delta * (value - st["mean"])) / (n + 1)
    st["var"] = max(st["var"], 1e-4)
    st["run_length"] = n + 1
    return None


def detect_threshold(metric_name: str, value: float):
    if metric_name == "error_rate" and value > ERROR_RATE_THRESHOLD:
        return {
            "detector": "threshold",
            "metric": metric_name,
            "value": round(value, 4),
            "threshold": ERROR_RATE_THRESHOLD,
            "explanation": (
                f"[threshold] error_rate={value:.4f} > clinical SLO "
                f"{ERROR_RATE_THRESHOLD}"
            ),
        }
    return None


def compute_confidence(metrics_ok: bool, multi_detector: bool) -> dict:
    score = 0.0
    breakdown = {}
    if metrics_ok:
        score += CONF_W["metrics"] * 100
        breakdown["metrics"] = round(CONF_W["metrics"] * 100, 1)
    else:
        breakdown["metrics"] = 0.0
    # Bonus when BOCPD + EWMA agree (explainable multi-detector consensus)
    if multi_detector:
        score += CONF_W["events"] * 100
        breakdown["detector_consensus"] = round(CONF_W["events"] * 100, 1)
    else:
        breakdown["detector_consensus"] = 0.0
    # Conservative placeholder for traces/logs until evidence pack fills them
    breakdown["traces"] = 0.0
    breakdown["logs"] = 0.0
    return {"score": round(min(score, 100.0), 1), "breakdown": breakdown}


def publish_pulse(event: dict):
    r = get_redis()
    if not r:
        return
    r.xadd(PULSE_STREAM, {"payload": json.dumps(event)}, maxlen=2000, approximate=True)


def run_detection_cycle():
    prom_metrics["detection_cycles_total"] += 1
    for service in SERVICES:
        try:
            svc_metrics = get_service_metrics(service)
            anomalies = []
            detectors_hit = set()

            for metric_name, value in svc_metrics.items():
                ewma = detect_ewma_zscore(service, metric_name, value)
                bocpd = detect_bocpd(service, metric_name, value)
                thresh = detect_threshold(metric_name, value)
                for hit in (ewma, bocpd, thresh):
                    if hit:
                        anomalies.append(hit)
                        detectors_hit.add(hit["detector"])

            if anomalies:
                multi = len(detectors_hit) >= 2
                conf = compute_confidence(True, multi)
                # Boost confidence when multi-detector
                if multi:
                    conf["score"] = min(100.0, conf["score"] + 15)
                event = {
                    "event_id": f"pulse-{int(time.time() * 1000)}",
                    "service": service,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "anomalies": anomalies,
                    "explanation": " | ".join(a["explanation"] for a in anomalies),
                    "confidence": conf,
                    "metrics_snapshot": svc_metrics,
                    "detectors": sorted(detectors_hit),
                    "domain": "clinical_care",
                }
                publish_pulse(event)
                pulse_history.append(event)
                prom_metrics["pulses_detected_total"] += 1
                logger.info(
                    f"[PULSE] {service} detectors={detectors_hit} conf={conf['score']}"
                )
        except Exception as e:
            prom_metrics["detection_errors_total"] += 1
            logger.error(f"Detection error {service}: {e}")


def detection_loop():
    logger.info(f"Pulse loop started interval={DETECTION_INTERVAL}s stream={PULSE_STREAM}")
    time.sleep(25)
    while True:
        try:
            run_detection_cycle()
        except Exception as e:
            logger.error(f"Cycle failed: {e}")
        time.sleep(DETECTION_INTERVAL)


@app.on_event("startup")
def start_worker():
    threading.Thread(target=detection_loop, daemon=True).start()


@app.get("/health")
def health():
    return {"status": "healthy", "service": "pulse-detector", "platform": "healops"}


@app.post("/detect")
def detect_now():
    run_detection_cycle()
    recent = list(pulse_history)[-10:]
    return {"status": "ok", "count": len(recent), "pulses": recent}


@app.get("/results")
def results(limit: int = 20):
    recent = list(pulse_history)[-limit:]
    return {"count": len(recent), "pulses": recent}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = [
        "# HELP pulses_detected_total Total pulses detected",
        "# TYPE pulses_detected_total counter",
        f'pulses_detected_total {prom_metrics["pulses_detected_total"]}',
        "# HELP detection_cycles_total Total cycles",
        "# TYPE detection_cycles_total counter",
        f'detection_cycles_total {prom_metrics["detection_cycles_total"]}',
        "# HELP detection_errors_total Errors",
        "# TYPE detection_errors_total counter",
        f'detection_errors_total {prom_metrics["detection_errors_total"]}',
    ]
    for key, st in bocpd_state.items():
        svc, met = key.split(":", 1)
        lines.append(
            f'bocpd_cp_prob{{service="{svc}",metric="{met}"}} {st.get("cp_prob", 0):.4f}'
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8101")))
