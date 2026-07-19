# HealOps Demo Story (3–5 minutes)

## Pitch (20s)

> “HealOps is a **clinical AIOps** control plane. We watch a care pathway (triage → appointment/lab → pharmacy), detect change-points with **BOCPD + EWMA**, open **cases**, decide with a unified **Heal-Brain**, actuate under risk gates, then **verify** recovery before we call it done — Detect → Decide → Verify.”

## Script

### 0:00 — Topology

Show Mermaid in README: triage fans out to appointment and lab; appointment depends on pharmacy. Emphasize multi-hop traces.

### 0:30 — One-shot

```bash
python scripts/demo_one_shot.py
```

Narrate: baseline load → lab analyzer chaos → force pulse → wait for case + verify.

### 1:30 — Ops Console

Open http://localhost:8200

- Case list with confidence and explanation strings (`[bocpd]`, `[ewma_zscore]`, `[threshold]`)
- Click a case → Decision + RCA + Verification JSON
- **View Trace** deep-link into Grafana Tempo

### 2:40 — Safety

Show a high-risk proposal pending approval (if triggered), or explain CLEAR_CHAOS auto path vs RESTART needing human.

### 3:10 — Verifier

Pipeline tab: DONE / RETRY history. Point out RETRY re-enters Heal-Brain — this is the Capstone differentiator.

### 3:40 — Learning

Learning tab: heal success rate, thumbs, **advisory** tuning only.

### 4:00 — Production upgrades

Kafka, Postgres, real K8s actuator, SSO — listed in ARCHITECTURE.md.

## Chaos recipes

```bash
python scripts/chaos.py --service lab --fault-mode lab_analyzer --error-rate 0.5
python scripts/chaos.py --service appointment --fault-mode slot_lock --error-rate 0.4
python scripts/chaos.py --service pharmacy --fault-mode formulary_sync --error-rate 0.5
python scripts/chaos.py --service triage --fault-mode ehr_timeout --error-rate 0.35
python scripts/chaos.py --reset --service all
```
