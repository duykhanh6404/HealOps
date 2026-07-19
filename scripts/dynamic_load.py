#!/usr/bin/env python3
"""Generate multi-stage clinical encounter load against triage-service."""

import argparse
import random
import time
import requests

TRIAGE = "http://localhost:8080/encounter"


def fire(n: int, delay: float, label: str):
    ok = fail = 0
    for i in range(n):
        payload = {
            "patient_id": f"P{random.randint(100000, 999999)}",
            "acuity": random.choice(["routine", "urgent", "emergency"]),
            "lab_panel": random.choice(["CBC", "BMP", "LIPID", "HbA1c"]),
        }
        try:
            r = requests.post(TRIAGE, json=payload, timeout=8)
            if r.status_code < 400 and r.json().get("status") in ("ok", "partial"):
                ok += 1
            else:
                fail += 1
        except Exception:
            fail += 1
        time.sleep(delay)
    print(f"[{label}] ok={ok} fail={fail}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", choices=["demo", "spike", "steady"], default="demo")
    args = p.parse_args()

    if args.profile == "steady":
        fire(40, 0.15, "steady")
    elif args.profile == "spike":
        fire(80, 0.05, "spike")
    else:
        print("HealOps load profile: normal → spike → chaos window → recovery")
        fire(25, 0.2, "normal")
        fire(50, 0.06, "spike")
        fire(30, 0.12, "sustain")
        print("Done — inject chaos separately if needed")


if __name__ == "__main__":
    main()
