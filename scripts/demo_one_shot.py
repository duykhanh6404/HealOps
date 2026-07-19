#!/usr/bin/env python3
"""
HealOps one-shot interview demo:
  load → chaos on lab → force detect → wait for case/verify → print summary
"""

import time
import requests

TRIAGE = "http://localhost:8080"
LAB = "http://localhost:8082"
PULSE = "http://localhost:8101"
CASES = "http://localhost:8102"
CONSOLE = "http://localhost:8200"


def main():
    print("=== HealOps one-shot demo ===")
    print("1) Baseline clinical encounters…")
    for i in range(15):
        try:
            requests.post(
                f"{TRIAGE}/encounter",
                json={"patient_id": f"P{1000+i}", "acuity": "routine", "lab_panel": "CBC"},
                timeout=6,
            )
        except Exception as e:
            print(f"  load warn: {e}")
        time.sleep(0.1)

    print("2) Inject lab analyzer chaos…")
    requests.post(
        f"{LAB}/chaos",
        json={"error_rate": 0.55, "extra_latency_ms": 400, "fault_mode": "lab_analyzer"},
        timeout=5,
    )

    print("3) Load under fault…")
    for i in range(25):
        try:
            requests.post(
                f"{TRIAGE}/encounter",
                json={"patient_id": f"P{2000+i}", "acuity": "urgent", "lab_panel": "BMP"},
                timeout=6,
            )
        except Exception:
            pass
        time.sleep(0.08)

    print("4) Force pulse detect…")
    try:
        r = requests.post(f"{PULSE}/detect", timeout=15)
        print(f"  pulse: {r.status_code} count={r.json().get('count')}")
    except Exception as e:
        print(f"  pulse failed: {e}")

    print("5) Wait for case-board + heal-brain + verify…")
    time.sleep(20)

    try:
        cases = requests.get(f"{CASES}/cases?limit=5", timeout=5).json().get("cases", [])
        print(f"  cases open in board: {len(cases)}")
        for c in cases[:3]:
            print(
                f"   - {c.get('id')} {c.get('service')} status={c.get('status')} "
                f"conf={c.get('confidence_score')}"
            )
            if c.get("verification"):
                print(f"     verify: {str(c.get('verification'))[:120]}")
    except Exception as e:
        print(f"  case fetch: {e}")

    print()
    print("Open Ops Console:", CONSOLE)
    print("Grafana:", "http://localhost:3000")
    print("Case Board API:", f"{CASES}/cases")
    print("=== Done ===")


if __name__ == "__main__":
    main()
