# HealOps Demo Story (3–5 minutes)

## Pitch

> “HealOps watches a **6-service clinical pathway**, detects change-points with **BOCPD + EWMA**, decides with **Heal-Brain**, actuates under risk gates, then **verifies**. Wrong diagnoses go to an **Error Vault** for offline model upgrade — we do **not** burn money learning online on bad labels. Quality is shown as **precision / recall / F1**.”

## Script

### Topology

Show 6-node graph: triage → appointment → pharmacy/billing; triage → lab → imaging.

### One-shot

```bash
python scripts/demo_one_shot.py
```

### Ops Console

http://localhost:8200 — cases, Trace links, Precision/Recall KPIs on dashboard.

### Error Vault

http://localhost:8200/vault

- Confusion matrix TP/FP/FN/TN  
- Precision, Recall, F1, RCA accuracy  
- Archived misdiagnoses table  
- Export JSONL  

### Offline eval

```bash
python evaluation/evaluate.py
```

Show `evaluation/results/quality_latest.json`.

### Chaos recipes

```bash
python scripts/chaos.py --service lab --fault-mode lab_analyzer --error-rate 0.5
python scripts/chaos.py --service billing --fault-mode claim_timeout --error-rate 0.4
python scripts/chaos.py --service imaging --fault-mode pacs_lag --error-rate 0.45
python scripts/chaos.py --service appointment --fault-mode slot_lock --error-rate 0.4
python scripts/chaos.py --reset --service all
```
