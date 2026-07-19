"""
Appointment Service — slot booking; pharmacy precheck + billing claim.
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
logger = logging.getLogger("appointment-service")

app = FastAPI(title="appointment-service", version="2.1.0")
tracer, meter = setup_otel("appointment-service", app)
add_common_routes(app, "appointment-service")

book_counter = meter.create_counter("appointments_total", description="Appointments booked")
book_histogram = meter.create_histogram("appointment_duration_seconds")

PHARMACY_URL = os.getenv("PHARMACY_SERVICE_URL", "http://pharmacy-service:8083")
BILLING_URL = os.getenv("BILLING_SERVICE_URL", "http://billing-service:8084")


@app.post("/book")
def book_slot(payload: dict = None):
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("appointment-service")

    patient_id = payload.get("patient_id", "P000")
    acuity = payload.get("acuity", "routine")

    with tracer.start_as_current_span("book-slot", attributes={"patient_id": patient_id}):
        try:
            with tracer.start_as_current_span("call-pharmacy"):
                r = requests.post(
                    f"{PHARMACY_URL}/precheck",
                    json={"patient_id": patient_id, "drug": "amoxicillin"},
                    timeout=5.0,
                )
                r.raise_for_status()
                pharmacy = r.json()
        except Exception as e:
            logger.warning(f"Pharmacy precheck failed (non-fatal): {e}")
            pharmacy = {"status": "skipped", "error": str(e)}

        slot_id = f"SLOT-{int(time.time() * 1000) % 100000}"

        try:
            with tracer.start_as_current_span("call-billing"):
                r = requests.post(
                    f"{BILLING_URL}/claim",
                    json={"patient_id": patient_id, "slot_id": slot_id, "acuity": acuity},
                    timeout=5.0,
                )
                r.raise_for_status()
                billing = r.json()
        except Exception as e:
            logger.warning(f"Billing claim failed (non-fatal): {e}")
            billing = {"status": "skipped", "error": str(e)}

        book_counter.add(1, {"acuity": acuity})
        book_histogram.record(time.time() - start)
        logger.info(f"Booked {slot_id} for {patient_id} acuity={acuity}")
        return {
            "status": "booked",
            "slot_id": slot_id,
            "patient_id": patient_id,
            "acuity": acuity,
            "pharmacy_precheck": pharmacy,
            "billing": billing,
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8081")))
