"""
Pharmacy Service — formulary precheck / dispense readiness (leaf service).
"""

import os
import sys
import logging
import time
import random
import uvicorn
from fastapi import FastAPI

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from shared.base_app import add_common_routes, inject_chaos
from shared.otel_setup import setup_otel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("pharmacy-service")

app = FastAPI(title="pharmacy-service", version="2.0.0")
tracer, meter = setup_otel("pharmacy-service", app)
add_common_routes(app, "pharmacy-service")

rx_counter = meter.create_counter("pharmacy_prechecks_total")
rx_histogram = meter.create_histogram("pharmacy_precheck_duration_seconds")


@app.post("/precheck")
def formulary_precheck(payload: dict = None):
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("pharmacy-service")

    patient_id = payload.get("patient_id", "P000")
    drug = payload.get("drug", "amoxicillin")

    with tracer.start_as_current_span("formulary-precheck", attributes={"drug": drug}):
        time.sleep(random.uniform(0.01, 0.04))
        available = random.random() > 0.05
        rx_counter.add(1, {"available": str(available)})
        rx_histogram.record(time.time() - start)
        logger.info(f"Precheck drug={drug} patient={patient_id} available={available}")
        return {
            "status": "ok" if available else "backorder",
            "drug": drug,
            "patient_id": patient_id,
            "in_stock": available,
            "warehouse": f"WH-{random.randint(1, 3)}",
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8083")))
