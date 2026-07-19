#!/usr/bin/env python3
"""
Offline quality report for HealOps — precision / recall / F1 / RCA accuracy.

Reads evaluation/scenarios.yaml (ground truth). Does NOT call LLMs and does NOT
auto-tune production thresholds. Optional: POST labels into error-vault.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parent


def load_scenarios(path: Path) -> list[dict]:
    if yaml is None:
        # minimal fallback if PyYAML missing: use bundled json
        j = path.with_suffix(".json")
        if j.exists():
            return json.loads(j.read_text(encoding="utf-8"))["scenarios"]
        raise SystemExit("Install pyyaml: pip install pyyaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data.get("scenarios", [])


def score(scenarios: list[dict]) -> dict:
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "wrong_rca": 0}
    by_service: dict[str, dict] = {}
    by_fault: dict[str, int] = {}

    for s in scenarios:
        lab = s.get("label", "tn")
        counts[lab] = counts.get(lab, 0) + 1
        svc = s.get("service", "unknown")
        by_service.setdefault(svc, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "wrong_rca": 0})
        by_service[svc][lab] = by_service[svc].get(lab, 0) + 1
        fault = s.get("fault") or "none"
        by_fault[fault] = by_fault.get(fault, 0) + 1

    det_tp = counts["tp"] + counts["wrong_rca"]
    det_fp = counts["fp"]
    det_fn = counts["fn"]
    det_tn = counts["tn"]

    def div(a, b):
        return round(a / b, 4) if b else None

    precision = div(det_tp, det_tp + det_fp)
    recall = div(det_tp, det_tp + det_fn)
    f1 = None
    if precision is not None and recall is not None and (precision + recall) > 0:
        f1 = round(2 * precision * recall / (precision + recall), 4)

    rca_acc = div(counts["tp"], counts["tp"] + counts["wrong_rca"])

    per_service = {}
    for svc, c in by_service.items():
        tp = c.get("tp", 0) + c.get("wrong_rca", 0)
        fp = c.get("fp", 0)
        fn = c.get("fn", 0)
        p = div(tp, tp + fp)
        r = div(tp, tp + fn)
        per_service[svc] = {
            "precision": p,
            "recall": r,
            "f1": round(2 * p * r / (p + r), 4) if p and r and (p + r) else None,
            "counts": c,
        }

    return {
        "n_scenarios": len(scenarios),
        "confusion": {
            "tp": det_tp,
            "fp": det_fp,
            "fn": det_fn,
            "tn": det_tn,
            "wrong_rca": counts["wrong_rca"],
            "raw": counts,
        },
        "metrics": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "specificity": div(det_tn, det_tn + det_fp),
            "accuracy": div(det_tp + det_tn, det_tp + det_tn + det_fp + det_fn),
            "rca_accuracy": rca_acc,
        },
        "by_service": per_service,
        "by_fault": by_fault,
        "online_learning": False,
        "note": "Offline labels only — use error-vault export to upgrade models offline",
    }


def print_report(report: dict) -> None:
    m = report["metrics"]
    c = report["confusion"]
    print("=" * 56)
    print("HealOps offline quality report")
    print("=" * 56)
    print(f"Scenarios: {report['n_scenarios']}")
    print()
    print("Confusion (detection-oriented)")
    print(f"  TP={c['tp']}  FP={c['fp']}  FN={c['fn']}  TN={c['tn']}  wrong_rca={c['wrong_rca']}")
    print()
    print("Metrics")
    print(f"  Precision : {m['precision']}")
    print(f"  Recall    : {m['recall']}")
    print(f"  F1        : {m['f1']}")
    print(f"  Specificity: {m['specificity']}")
    print(f"  Accuracy  : {m['accuracy']}")
    print(f"  RCA acc.  : {m['rca_accuracy']}")
    print()
    print("Per-service precision / recall")
    for svc, row in sorted(report["by_service"].items()):
        print(f"  {svc:24} P={row['precision']}  R={row['recall']}  F1={row['f1']}")
    print()
    print("Fault mix:", report["by_fault"])
    print("=" * 56)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scenarios", default=str(ROOT / "scenarios.yaml"))
    p.add_argument("--out", default=str(ROOT / "results" / "quality_latest.json"))
    p.add_argument("--push-vault", action="store_true", help="POST labels to error-vault")
    p.add_argument("--vault-url", default="http://localhost:8106")
    args = p.parse_args()

    scenarios = load_scenarios(Path(args.scenarios))
    report = score(scenarios)
    print_report(report)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {out}")

    if args.push_vault:
        try:
            import requests
        except ImportError:
            print("requests required for --push-vault", file=sys.stderr)
            sys.exit(1)
        for s in scenarios:
            body = {
                "case_id": f"EVAL-{s['id']}",
                "service": s.get("service", ""),
                "outcome": s["label"],
                "predicted": s.get("predicted_root_wrong") or s.get("fault") or "none",
                "ground_truth": s.get("fault") or "none",
                "scenario_id": s["id"],
                "source": "offline_eval",
                "notes": "from evaluation/evaluate.py",
            }
            try:
                requests.post(f"{args.vault_url}/v1/labels", json=body, timeout=3)
            except Exception as e:
                print(f"vault push fail {s['id']}: {e}")
        try:
            q = requests.get(f"{args.vault_url}/v1/quality", timeout=5).json()
            print("Vault quality:", json.dumps(q.get("metrics"), indent=2))
        except Exception as e:
            print(f"vault quality: {e}")


if __name__ == "__main__":
    main()
