# HealOps Architecture & Trade-offs

## Why this shape

Many AIOps demos stop at **detect → ticket → maybe remediate**. HealOps adds an explicit **Verify** stage (from Capstone Detect→Decide→Verify) so the control plane can prove recovery, retry with a new plan, or escalate — instead of assuming the actuator always worked.

## System diagram

```mermaid
flowchart TD
    Apps["triage · appointment · lab · pharmacy"] --> LGTM["LGTM"]
    LGTM --> Pulse["pulse-detector"]
    Pulse -->|XADD healops:pulses| Board["case-board"]
    Board --> Brain["heal-brain"]
    Brain -->|conf low| Esc["escalate"]
    Brain -->|conf med/high| Act["actuator"]
    Act --> Ver["verifier"]
    Ver -->|RETRY| Brain
    Ver -->|DONE| Done["resolved case"]
    Ver --> Learn["learning-loop"]
```

## Clinical topology

```text
triage-service (:8080)
  ├─► appointment-service (:8081)
  │     └─► pharmacy-service (:8083)
  └─► lab-service (:8082)
```

Multi-hop traces support wrong-hop RCA: a triage error may be a lab analyzer backlog.

## Algorithms

| Component | Method | Why |
|-----------|--------|-----|
| Pulse | BOCPD-inspired cp_prob + EWMA z-score + absolute error SLO | Explainable + regime-shift aware |
| Confidence | Metrics weight + multi-detector consensus bonus | Reward agreement between BOCPD & EWMA |
| RCA | Topology neighbors + BARO-style error ranking + YAML patterns | Grounded without always spending LLM tokens |
| Decide | Bands 80 / 55 (configurable) | Tunable auto / RCA / escalate gates |
| Verify | Health probe + error/latency SLO → DONE/RETRY/ROLLBACK/ESCALATE | Closes the loop honestly |

## What is demo-grade

| Area | Demo | Production |
|------|------|------------|
| Bus | Redis Streams | Kafka / NATS JetStream + DLQ |
| Cases | SQLite volume | Postgres |
| Actuate | Chaos reset as restart stand-in | GitOps / K8s API with policy engine |
| UI | FastAPI HTML | SSO portal + RBAC |
| Multi-tenant | Single compose network | Namespace isolation |

## Safety invariants

1. High-risk actions need approval (+ optional API key)  
2. Heal-Brain never force-executes — actuator + human gate  
3. Verifier can RETRY or ESCALATE; success is measured, not assumed  
4. Learning-loop tips are advisory only  

