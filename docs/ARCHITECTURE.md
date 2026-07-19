# HealOps Architecture & Trade-offs

## Loop

Detect → Decide → Actuate → **Verify**. Failed or wrong outcomes → **Error Vault** (offline).

```mermaid
flowchart TD
    Apps["6 clinical services"] --> LGTM
    LGTM --> Pulse
    Pulse --> Board
    Board --> Brain
    Brain --> Act
    Act --> Ver
    Ver -->|RETRY| Brain
    Ver -->|ESCALATE/ROLLBACK| Vault["error-vault"]
    Human["operator FP / wrong RCA"] --> Vault
    Vault --> Export["JSONL export"]
    Export --> Offline["offline model upgrade"]
```

## Topology (6 services)

```text
triage-service (:8080)
  ├─► appointment-service (:8081)
  │     ├─► pharmacy-service (:8083)
  │     └─► billing-service  (:8084)
  └─► lab-service (:8082)
        └─► imaging-service (:8085)
```

Deeper multi-hop than a 4-node fan-out — better wrong-hop RCA stories.

## Why no online learning

| Online “learn” | Problem |
|----------------|---------|
| Auto-tune thresholds on every FP | Oscillation, thrash |
| Fine-tune LLM on wrong RCA live | Token cost + pollution of prod path |
| Closed-loop reward on noisy labels | Amplifies mistakes |

**HealOps choice:** archive misdiagnoses + labels → compute **precision / recall / F1** for dashboards → **export JSONL** for offline curation / retrain. Production gates stay human-reviewed.

## Quality metrics

| Metric | Formula |
|--------|---------|
| Precision | TP / (TP + FP) |
| Recall | TP / (TP + FN) |
| F1 | 2PR / (P+R) |
| RCA accuracy | correct_rca / (correct_rca + wrong_rca) |

Sources:

1. `evaluation/scenarios.yaml` + `evaluate.py` (batch offline)  
2. `error-vault` labels (seed + human + verifier archives)

## Algorithms

| Component | Method |
|-----------|--------|
| Pulse | BOCPD-inspired cp + EWMA z-score + error SLO |
| RCA | Topology neighbors + BARO-style ranking + YAML patterns |
| Decide | Bands 80 / 55 |
| Verify | Health + error/latency SLO → DONE/RETRY/ROLLBACK/ESCALATE |

## Demo vs production

| Demo | Production |
|------|------------|
| Redis Streams | Kafka + DLQ |
| SQLite cases / vault | Postgres |
| Chaos reset ≈ restart | Real K8s actuator + policy |
| Seeded labels | SRE review workflow + offline training jobs |
