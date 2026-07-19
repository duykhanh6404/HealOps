"""
Billing Service — claim / charge estimate (leaf under appointment).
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
logger = logging.getLogger("billing-service")

app = FastAPI(title="billing-service", version="2.1.0")
tracer, meter = setup_otel("billing-service", app)
add_common_routes(app, "billing-service")

claim_counter = meter.create_counter("billing_claims_total")
claim_histogram = meter.create_histogram("billing_claim_duration_seconds")


@app.post("/claim")
def open_claim(payload: dict = None):
    if payload is None:
        payload = {}
    start = time.time()
    inject_chaos("billing-service")

    patient_id = payload.get("patient_id", "P000")
    slot_id = payload.get("slot_id", "SLOT-0")
    acuity = payload.get("acuity", "routine")

    with tracer.start_as_current_span("open-claim", attributes={"patient_id": patient_id}):
        time.sleep(random.uniform(0.01, 0.04))
        base = {"routine": 120.0, "urgent": 280.0, "emergency": 650.0}.get(acuity, 150.0)
        amount = round(base + random.uniform(0, 40), 2)
        claim_id = f"CLM-{int(time.time() * 1000) % 100000}"
        claim_counter.add(1, {"acuity": acuity})
        claim_histogram.record(time.time() - start)
        logger.info(f"Claim {claim_id} patient={patient_id} amount={amount}")
        return {
            "status": "estimated",
            "claim_id": claim_id,
            "patient_id": patient_id,
            "slot_id": slot_id,
            "amount_usd": amount,
            "payer": random.choice(["self-pay", "insurance-A", "insurance-B"]),
        }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8084")))
