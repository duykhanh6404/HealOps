#!/usr/bin/env python3
"""Inject clinical-domain chaos into HealOps demo services."""

import argparse
import requests

SERVICES = {
    "triage": ("http://localhost:8080", "triage-service"),
    "appointment": ("http://localhost:8081", "appointment-service"),
    "lab": ("http://localhost:8082", "lab-service"),
    "pharmacy": ("http://localhost:8083", "pharmacy-service"),
    "billing": ("http://localhost:8084", "billing-service"),
    "imaging": ("http://localhost:8085", "imaging-service"),
}

FAULT_MODES = [
    "ehr_timeout",
    "slot_lock",
    "lab_analyzer",
    "formulary_sync",
    "claim_timeout",
    "pacs_lag",
    "db_pool",
    "cache_miss",
    "oom",
    "dns",
    "hl7_parse",
]


def main():
    p = argparse.ArgumentParser(description="HealOps clinical chaos")
    p.add_argument("--service", choices=list(SERVICES) + ["all"], default="lab")
    p.add_argument("--error-rate", type=float, default=0.45)
    p.add_argument("--latency-ms", type=int, default=200)
    p.add_argument("--fault-mode", default="lab_analyzer", choices=FAULT_MODES)
    p.add_argument("--reset", action="store_true")
    args = p.parse_args()

    targets = list(SERVICES) if args.service == "all" else [args.service]
    for name in targets:
        base, _ = SERVICES[name]
        if args.reset:
            r = requests.post(f"{base}/chaos/reset", timeout=5)
            print(f"RESET {name}: {r.status_code} {r.text}")
        else:
            body = {
                "error_rate": args.error_rate,
                "extra_latency_ms": args.latency_ms,
                "fault_mode": args.fault_mode,
            }
            r = requests.post(f"{base}/chaos", json=body, timeout=5)
            print(f"CHAOS {name}: {r.status_code} {r.text}")


if __name__ == "__main__":
    main()
