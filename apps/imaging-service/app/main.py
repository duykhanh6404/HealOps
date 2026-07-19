"""
Imaging Service — radiology/DICOM schedule after lab order (leaf under lab).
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
logger = logging.getLogger("imaging-service")

app = FastAPI(title="imaging-service", version="2.1.0")
tracer, meter = setup_otel("imaging-service", app)
add_common_routes(app, "imaging-service")

img_counter = meter.create_counter("imaging_orders_total")
img_histogram = meter.create_histogram("imaging_order_duration_seconds")


@app.post("/schedule")
def schedule_imaging(payload: dict = None):
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("imaging-service")

    patient_id = payload.get("patient_id", "P000")
    modality = payload.get("modality", "XRAY")
    lab_order_id = payload.get("lab_order_id", "")

    with tracer.start_as_current_span("schedule-imaging", attributes={"modality": modality}):
        time.sleep(random.uniform(0.02, 0.06))
        study_id = f"IMG-{int(time.time() * 1000) % 100000}"
        img_counter.add(1, {"modality": modality})
        img_histogram.record(time.time() - start)
        logger.info(f"Imaging {study_id} modality={modality} patient={patient_id}")
        return {
            "status": "scheduled",
            "study_id": study_id,
            "patient_id": patient_id,
            "lab_order_id": lab_order_id,
            "modality": modality,
            "eta_minutes": random.randint(20, 120),
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8085")))
