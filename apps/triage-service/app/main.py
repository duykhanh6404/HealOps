"""
Triage Service — clinical pathway entry point.

Topology (6 services):
  triage → appointment → pharmacy
                      → billing
  triage → lab → imaging
"""

import os
import sys
import logging
import time
import uvicorn
import requests
from fastapi import FastAPI

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from shared.base_app import add_common_routes, inject_chaos
from shared.otel_setup import setup_otel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("triage-service")

app = FastAPI(title="triage-service", version="2.1.0")
tracer, meter = setup_otel("triage-service", app)
add_common_routes(app, "triage-service")

triage_counter = meter.create_counter("triages_total", description="Total triage encounters")
triage_histogram = meter.create_histogram("triage_duration_seconds", description="Triage latency")
error_counter = meter.create_counter("triage_errors_total", description="Triage errors")

APPOINTMENT_URL = os.getenv("APPOINTMENT_SERVICE_URL", "http://appointment-service:8081")
LAB_URL = os.getenv("LAB_SERVICE_URL", "http://lab-service:8082")


@app.post("/encounter")
def open_encounter(payload: dict = None):
    """
    Open a clinical encounter:
    1. Book appointment (pharmacy precheck + billing claim)
    2. Order lab panel (may schedule imaging)
    """
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("triage-service")

    patient_id = payload.get("patient_id", f"P{int(time.time()) % 1000000}")
    acuity = payload.get("acuity", "routine")
    panel = payload.get("lab_panel", "CBC")

    with tracer.start_as_current_span(
        "open-encounter",
        attributes={"patient_id": patient_id, "acuity": acuity},
    ):
        appt_result = None
        lab_result = None

        try:
            with tracer.start_as_current_span("call-appointment"):
                r = requests.post(
                    f"{APPOINTMENT_URL}/book",
                    json={"patient_id": patient_id, "acuity": acuity},
                    timeout=8.0,
                )
                r.raise_for_status()
                appt_result = r.json()
        except Exception as e:
            error_counter.add(1, {"stage": "appointment"})
            logger.error(f"Appointment call failed: {e}")
            return {"status": "failed", "stage": "appointment", "error": str(e)}

        try:
            with tracer.start_as_current_span("call-lab"):
                r = requests.post(
                    f"{LAB_URL}/order",
                    json={"patient_id": patient_id, "panel": panel, "with_imaging": True},
                    timeout=8.0,
                )
                r.raise_for_status()
                lab_result = r.json()
        except Exception as e:
            error_counter.add(1, {"stage": "lab"})
            logger.error(f"Lab order failed: {e}")
            return {
                "status": "partial",
                "stage": "lab",
                "appointment": appt_result,
                "error": str(e),
            }

        triage_counter.add(1, {"status": "ok", "acuity": acuity})
        triage_histogram.record(time.time() - start)
        logger.info(f"Encounter opened patient={patient_id} acuity={acuity}")
        return {
            "status": "ok",
            "encounter_id": f"ENC-{int(time.time() * 1000)}",
            "patient_id": patient_id,
            "appointment": appt_result,
            "lab": lab_result,
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
