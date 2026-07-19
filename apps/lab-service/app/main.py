"""
Lab Service — diagnostic panel ordering; fans out to imaging when needed.
"""

import os
import sys
import logging
import time
import random
import uvicorn
import requests
from fastapi import FastAPI

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from shared.base_app import add_common_routes, inject_chaos
from shared.otel_setup import setup_otel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger("lab-service")

app = FastAPI(title="lab-service", version="2.1.0")
tracer, meter = setup_otel("lab-service", app)
add_common_routes(app, "lab-service")

order_counter = meter.create_counter("lab_orders_total")
order_histogram = meter.create_histogram("lab_order_duration_seconds")

IMAGING_URL = os.getenv("IMAGING_SERVICE_URL", "http://imaging-service:8085")


@app.post("/order")
def order_panel(payload: dict = None):
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("lab-service")

    patient_id = payload.get("patient_id", "P000")
    panel = payload.get("panel", "CBC")
    with_imaging = payload.get("with_imaging", True)

    with tracer.start_as_current_span("lab-order", attributes={"panel": panel}):
        time.sleep(random.uniform(0.01, 0.05))
        order_id = f"LAB-{int(time.time() * 1000) % 100000}"

        imaging = None
        if with_imaging:
            try:
                with tracer.start_as_current_span("call-imaging"):
                    r = requests.post(
                        f"{IMAGING_URL}/schedule",
                        json={
                            "patient_id": patient_id,
                            "lab_order_id": order_id,
                            "modality": "XRAY" if panel in ("CBC", "BMP") else "CT",
                        },
                        timeout=5.0,
                    )
                    r.raise_for_status()
                    imaging = r.json()
            except Exception as e:
                logger.warning(f"Imaging schedule failed (non-fatal): {e}")
                imaging = {"status": "skipped", "error": str(e)}

        order_counter.add(1, {"panel": panel})
        order_histogram.record(time.time() - start)
        logger.info(f"Lab order {order_id} panel={panel} patient={patient_id}")
        return {
            "status": "ordered",
            "order_id": order_id,
            "panel": panel,
            "patient_id": patient_id,
            "eta_minutes": random.randint(15, 90),
            "imaging": imaging,
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8082")))
