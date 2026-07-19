# HealOps

**Clinical AIOps closed loop** — Pulse → Case → Heal-Brain → Actuate → **Verify**.  
Wrong outcomes go to **Error Vault** (offline archive for model upgrade — **no online learning**).

```bash
cp .env.example .env
docker compose up -d --build
python scripts/demo_one_shot.py
python evaluation/evaluate.py   # precision / recall / F1 report
# Ops Console http://localhost:8200  ·  Grafana http://localhost:3000
```

---

## Highlights

| Theme | HealOps |
|-------|---------|
| **Domain** | 6-service clinical pathway |
| **Loop** | Detect → Decide → Verify (DONE / RETRY / ROLLBACK / ESCALATE) |
| **Brain** | Unified Heal-Brain (policy + BARO topology RCA) |
| **Queue** | Redis Streams (`healops:pulses`) |
| **Detection** | BOCPD-inspired + EWMA + SLO threshold |
| **Quality** | Offline **precision / recall / F1 / RCA accuracy** |
| **Errors** | **Error Vault** stores misdiagnoses — export JSONL, upgrade models offline |

---

## Clinical topology (6 services)

```mermaid
flowchart LR
  T[triage :8080]
  A[appointment :8081]
  L[lab :8082]
  P[pharmacy :8083]
  B[billing :8084]
  I[imaging :8085]
  T -->|book| A
  T -->|order| L
  A -->|precheck| P
  A -->|claim| B
  L -->|schedule| I
```

```text
triage-service
  ├─► appointment-service
  │     ├─► pharmacy-service
  │     └─► billing-service
  └─► lab-service
        └─► imaging-service
```

---

## Architecture

```mermaid
flowchart TD
  Apps["triage · appt · lab · pharmacy · billing · imaging"] --> LGTM["LGTM"]
  LGTM --> Pulse["pulse-detector"]
  Pulse -->|Redis Stream| Board["case-board"]
  Board --> Brain["heal-brain"]
  Brain --> Act["actuator"]
  Act --> Ver["verifier"]
  Ver -->|RETRY| Brain
  Ver -->|failed heal| Vault["error-vault"]
  Board --> Console["ops-console"]
  Vault --> Offline["offline model upgrade"]
```

**No online learning:** wrong RCA / FP / failed heal are **archived**, not used to auto-tune live thresholds (cost & safety).

---

## Quality metrics (precision / recall)

Offline suite: `evaluation/scenarios.yaml` (30 labeled scenarios).

```bash
python evaluation/evaluate.py
# → evaluation/results/quality_latest.json
```

Example headline numbers (from labeled set):

| Metric | Meaning |
|--------|---------|
| **Precision** | TP / (TP+FP) — of raised pulses, how many were real faults |
| **Recall** | TP / (TP+FN) — of real faults, how many we caught |
| **F1** | Harmonic mean of P & R |
| **RCA accuracy** | Correct root among true positives |

Also live on **Error Vault** UI (`/vault`) and Prometheus gauges: `healops_precision`, `healops_recall`, `healops_f1`.

---

## Ports

| Component | Port |
|-----------|------|
| triage … imaging | 8080–8085 |
| pulse-detector | 8101 |
| case-board | 8102 |
| heal-brain | 8103 |
| actuator | 8104 |
| verifier | 8105 |
| **error-vault** | **8106** |
| ops-console | 8200 |
| Grafana | 3000 |

---

## Demo

```bash
python scripts/dynamic_load.py --profile demo
python scripts/chaos.py --service lab --fault-mode lab_analyzer --error-rate 0.5
python scripts/chaos.py --service billing --fault-mode claim_timeout --error-rate 0.4
python scripts/chaos.py --service imaging --fault-mode pacs_lag --error-rate 0.45
python scripts/demo_one_shot.py
python evaluation/evaluate.py
```

Talk track: [docs/DEMO_STORY.md](docs/DEMO_STORY.md) · architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## Project layout

```text
HealOps/
├── apps/                 # triage, appointment, lab, pharmacy, billing, imaging
├── control-plane/
│   ├── pulse-detector/
│   ├── case-board/
│   ├── heal-brain/
│   ├── actuator/
│   ├── verifier/
│   ├── error-vault/      # misdiagnoses + P/R labels (offline)
│   └── ops-console/
├── evaluation/           # scenarios + evaluate.py → precision/recall
├── config/
└── docs/
```

---

## Safety

1. High-risk actuate needs approval  
2. Verifier owns DONE — success is measured  
3. Error Vault never auto-applies threshold changes  
4. Model upgrades happen **offline** from exported JSONL  

## License

MIT — portfolio use. Never commit `.env` secrets.
