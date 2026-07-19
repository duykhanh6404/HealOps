"""
Shared base for HealOps clinical demo microservices.
Health, chaos injection, and clinical-flavored fault logs.
"""

import os
import time
import random
import logging
import threading
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional

logger = logging.getLogger(__name__)


class ChaosConfig(BaseModel):
    error_rate: float = 0.0
    extra_latency_ms: int = 0
    fault_mode: Optional[str] = None


class ChaosState:
    def __init__(self):
        self._lock = threading.Lock()
        self.error_rate: float = 0.0
        self.extra_latency_ms: int = 0
        self.fault_mode: Optional[str] = None

    def update(self, config: ChaosConfig):
        with self._lock:
            self.error_rate = config.error_rate
            self.extra_latency_ms = config.extra_latency_ms
            self.fault_mode = config.fault_mode

    def reset(self):
        with self._lock:
            self.error_rate = 0.0
            self.extra_latency_ms = 0
            self.fault_mode = None

    def should_fail(self) -> bool:
        with self._lock:
            return random.random() < self.error_rate

    def get_latency(self) -> float:
        with self._lock:
            return self.extra_latency_ms / 1000.0

    def get_fault_mode(self) -> Optional[str]:
        with self._lock:
            return self.fault_mode

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "error_rate": self.error_rate,
                "extra_latency_ms": self.extra_latency_ms,
                "fault_mode": self.fault_mode,
            }


chaos = ChaosState()

# Clinical-domain fault messages (NOT e-commerce)
FAULT_LOG_MESSAGES = {
    "ehr_timeout": "ERROR EHR interface timeout — system={system} patient_id={pid} elapsed={elapsed}ms",
    "slot_lock": "ERROR appointment slot lock contention — clinic={clinic} waited={waited}ms",
    "lab_analyzer": "ERROR lab analyzer queue saturated — analyzer={analyzer} backlog={backlog}",
    "formulary_sync": "ERROR pharmacy formulary sync stalled — warehouse={wh} lag_s={lag}",
    "db_pool": "ERROR clinical DB connection pool exhausted — active={active} max={max} wait_queue={wait}",
    "cache_miss": "WARN clinical cache miss storm — hit_rate={rate:.2f} evictions={evict}/s",
    "oom": "CRITICAL pod memory pressure — rss={rss}MB limit={limit}MB",
    "dns": "ERROR service DNS failure — host={host} attempts={attempts}",
    "hl7_parse": "ERROR HL7/FHIR message parse failure — message_type={mtype} code={code}",
    "claim_timeout": "ERROR billing claim gateway timeout — claim_id={cid} payer={payer} elapsed={elapsed}ms",
    "pacs_lag": "ERROR PACS/DICOM retrieve lag — study={study} modality={modality} lag_s={lag}",
}


def inject_chaos(service_name: str):
    latency = chaos.get_latency()
    if latency > 0:
        time.sleep(latency)

    if chaos.should_fail():
        fault = chaos.get_fault_mode() or "generic"
        msg = FAULT_LOG_MESSAGES.get(
            fault, f"ERROR {service_name} clinical pathway failure — fault_mode={fault}"
        )
        msg = msg.format(
            system="Epic-sim", pid=f"P{random.randint(100000, 999999)}",
            elapsed=random.randint(8000, 30000),
            clinic=f"clinic-{random.randint(1, 8)}", waited=random.randint(3000, 12000),
            analyzer=f"A{random.randint(1, 4)}", backlog=random.randint(40, 200),
            wh=f"WH-{random.randint(1, 3)}", lag=random.randint(30, 600),
            active=random.randint(45, 50), max=50, wait=random.randint(10, 30),
            rate=random.uniform(0.1, 0.3), evict=random.randint(500, 2000),
            rss=random.randint(450, 512), limit=512,
            host=f"{service_name}.svc.cluster.local", attempts=3,
            mtype="ORU^R01", code=random.randint(400, 499),
            cid=f"CLM-{random.randint(10000, 99999)}",
            payer=random.choice(["insurance-A", "insurance-B", "self-pay"]),
            study=f"IMG-{random.randint(10000, 99999)}",
            modality=random.choice(["XRAY", "CT", "MRI"]),
        )
        logger.error(msg)
        raise HTTPException(status_code=500, detail=msg)


def add_common_routes(app: FastAPI, service_name: str):
    @app.get("/health")
    def health():
        return {"status": "healthy", "service": service_name, "platform": "healops"}

    @app.post("/chaos")
    def set_chaos(config: ChaosConfig):
        chaos.update(config)
        logger.warning(f"[CHAOS] {service_name}: {config.model_dump()}")
        return {"status": "chaos_configured", "service": service_name, **chaos.snapshot()}

    @app.post("/chaos/reset")
    def reset_chaos():
        chaos.reset()
        logger.info(f"[CHAOS] {service_name} reset")
        return {"status": "chaos_reset", "service": service_name}

    @app.get("/chaos/status")
    def chaos_status():
        return {"service": service_name, **chaos.snapshot()}
