# HealOps

**Clinical AIOps closed loop** — Pulse (detect) → Case → Heal-Brain (decide + RCA) → Actuate → **Verify** → Learn.

Portfolio project for SRE / Platform / AIOps interviews. Built around a **Detect → Decide → Verify** engine loop (Capstone heritage: BOCPD-style change points + BARO neighbor ranking + post-heal verifier), not a generic e-commerce ticket pipeline.

```bash
cp .env.example .env
docker compose up -d --build
# wait for LGTM + services
python scripts/demo_one_shot.py
# Ops Console http://localhost:8200  ·  Grafana http://localhost:3000
```

Without LLM keys, RCA still runs via **config patterns + BARO ranking** (safety over silence).

---

## What makes this different

| Theme | HealOps choice |
|-------|----------------|
| **Domain** | Clinical care pathway (triage → appointment/lab → pharmacy) |
| **Loop** | Explicit **Verify** stage: DONE / RETRY / ROLLBACK / ESCALATE |
| **Control plane** | Unified **Heal-Brain** (decide + RCA together), not split micro-UIs |
| **Queue** | Redis **Streams** consumer group (`healops:pulses`) |
| **Detection** | BOCPD-inspired change-point + EWMA/z-score + SLO threshold |
| **UI** | Single **FastAPI HTML** console (`:8200`) |
| **Learning** | Merged feedback + engine QA in **learning-loop** |

---

## Architecture

```mermaid
flowchart TD
  Apps["triage · appointment · lab · pharmacy"] --> LGTM["LGTM Prom/Loki/Tempo"]
  LGTM --> Pulse["pulse-detector: BOCPD + EWMA"]
  Pulse -->|Redis Stream| Board["case-board"]
  Board --> Brain["heal-brain: decide + BARO RCA"]
  Brain -->|high/med conf| Act["actuator: risk-gated"]
  Brain -->|low conf| Esc["escalate on-call"]
  Act --> Ver["verifier: DONE/RETRY/ROLLBACK/ESCALATE"]
  Ver -->|RETRY| Brain
  Ver --> Learn["learning-loop"]
  Board --> Console["ops-console :8200"]
  Board --> Graf["Grafana deep-links"]
```

### Clinical topology

```mermaid
flowchart LR
  T[triage-service :8080]
  A[appointment-service :8081]
  L[lab-service :8082]
  P[pharmacy-service :8083]
  T -->|book| A
  T -->|order| L
  A -->|precheck| P
```

### Pipeline stages

1. **Observability** — OTel RED metrics/traces/logs into Grafana LGTM  
2. **Pulse detection** — BOCPD change-point + EWMA + absolute error SLO  
3. **Case board** — correlate pulses → clinical cases (noise control)  
4. **Heal-Brain** — confidence bands route actuate / RCA / escalate  
5. **Actuator** — low-risk auto; high-risk needs approval  
6. **Verifier** — re-check health + SLO; RETRY re-enters decide  
7. **Learning loop** — thumbs + heal-success + advisory tuning only  

---

## Ports

| Component | Port | Role |
|-----------|------|------|
| Grafana LGTM | 3000 / 9090 / 3100 / 3200 | Observe |
| triage / appointment / lab / pharmacy | 8080–8083 | Clinical demo apps |
| pulse-detector | **8101** | BOCPD + EWMA |
| case-board | **8102** | Cases + Trace links |
| heal-brain | **8103** | Decide + RCA |
| actuator | **8104** | Risk-gated remediate |
| verifier | **8105** | Post-heal policy |
| learning-loop | **8106** | Feedback + QA |
| **ops-console** | **8200** | Unified HTML UI |

---

## Quick demo (3–5 min)

```bash
python scripts/dynamic_load.py --profile demo
python scripts/chaos.py --service lab --error-rate 0.5 --fault-mode lab_analyzer
python scripts/demo_one_shot.py
```

Talk track: [docs/DEMO_STORY.md](docs/DEMO_STORY.md) · trade-offs: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

| Minute | Show |
|--------|------|
| 0:00 | Clinical topology + DDV loop |
| 0:40 | `demo_one_shot.py` |
| 1:30 | Ops Console cases + explanation |
| 2:10 | View Trace → Grafana Tempo |
| 2:50 | Verifier DONE/RETRY |
| 3:30 | Learning advisory (not auto-tune) |

---

## Project layout

```text
HealOps/
├── apps/                      # clinical pathway microservices
│   ├── triage-service/
│   ├── appointment-service/
│   ├── lab-service/
│   └── pharmacy-service/
├── control-plane/
│   ├── pulse-detector/        # BOCPD + EWMA → Redis Streams
│   ├── case-board/            # cases + correlation
│   ├── heal-brain/            # decide + BARO/rules RCA
│   ├── actuator/              # gated remediation
│   ├── verifier/              # post-heal policy (unique)
│   ├── learning-loop/         # feedback + QA merged
│   └── ops-console/           # FastAPI HTML UI
├── config/                    # topology + RCA patterns
├── scripts/                   # chaos, load, one-shot
└── docs/
```

---

## Configuration highlights

| Env | Purpose |
|-----|---------|
| `BOCPD_HAZARD` / `BOCPD_THRESHOLD` | Change-point sensitivity |
| `DECISION_HIGH_CONFIDENCE` | Gated actuate band (default 80) |
| `VERIFY_ERROR_RATE_SLO` | Post-heal error gate |
| `LLM_PROVIDER` | `none` / `openai` / `anthropic` / `bedrock` |
| `REMEDIATION_API_KEY` | Optional approve/execute auth |

---

## Production honesty

| Demo | Production direction |
|------|----------------------|
| Redis Streams single consumer group | Kafka / multi-region + DLQ |
| SQLite cases | Postgres + migrations |
| Simulated restart = chaos reset | Real K8s actuator + admission control |
| Laptop LGTM all-in-one | Managed observability + HA |

Safety invariants:

1. High-risk actuate requires human approval  
2. Auto path only **proposes** — verifier owns DONE  
3. RCA fails open to rules — never silent black-hole  
4. Tuning tips are advisory only  

---

## License

MIT — portfolio / workshop. Never commit `.env` secrets.
