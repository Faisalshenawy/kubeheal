# KubeHeal Architecture Diagrams

## 1. Overall System Architecture

```mermaid
flowchart LR
    U[User / Researcher] --> CLI[KubeHeal CLI]

    CLI --> LAB[kubeheal lab]
    CLI --> CLEAN[kubeheal clean]
    CLI --> CHAOS[kubeheal chaos]
    CLI --> REPORT[kubeheal report]

    LAB --> LOCUST[Locust Traffic Generator]
    LAB --> ENGINE[Self-Healing Engine]

    LOCUST --> FRONTEND[Frontend Service]

    subgraph K8S[Kubernetes Cluster - Google Online Boutique]
        FRONTEND --> CART[Cart Service]
        FRONTEND --> PRODUCT[Product Catalog Service]
        FRONTEND --> RECO[Recommendation Service]
        FRONTEND --> CHECKOUT[Checkout Service]
        CHECKOUT --> PAYMENT[Payment Service]
        CHECKOUT --> SHIPPING[Shipping Service]
        CHECKOUT --> EMAIL[Email Service]
        CART --> REDIS[Redis Cart]
    end

    subgraph OBS[Observability Layer]
        ISTIO[Istio / Envoy Metrics]
        PROM[Prometheus]
        GRAFANA[Grafana Dashboard]
        KIALI[Kiali Service Mesh View]
    end

    K8S --> ISTIO
    ISTIO --> PROM
    PROM --> ENGINE

    subgraph AI[Decision Layer]
        LLM[Local LLM via Ollama]
        POLICY[Policy-Aware Decision Layer]
    end

    ENGINE --> LLM
    LLM --> POLICY
    ENGINE --> POLICY

    POLICY --> ACTIONS[Kubernetes Healing Actions]
    ACTIONS --> RESTART[RESTART Pod]
    ACTIONS --> SCALE[SCALE_UP Deployment]
    ACTIONS --> IGNORE[IGNORE]

    RESTART --> K8S
    SCALE --> K8S

    CHAOS --> CHAOSMESH[Chaos Mesh]
    CHAOSMESH --> K8S

    ENGINE --> LOGS[healing_log.jsonl]
    CHAOS --> CLOGS[chaos_log.jsonl]
    REPORT --> LOGS
    REPORT --> CLOGS
    REPORT --> OUT[CSV / JSON / Markdown Reports]
```

---

## 2. Self-Healing Decision Flow

```mermaid
flowchart TD
    START[Start Scan Cycle] --> LIST[List Pods in microservices namespace]
    LIST --> METRICS[Collect Metrics]

    METRICS --> CPU[CPU Usage]
    METRICS --> MEM[Memory Usage]
    METRICS --> RPS[Request Rate]
    METRICS --> ERR[Error Rate]
    METRICS --> STATUS[Pod Status: Restarts, OOMKilled, CrashLoop]

    CPU --> DETECT[Deterministic Anomaly Detector]
    MEM --> DETECT
    RPS --> DETECT
    ERR --> DETECT
    STATUS --> DETECT

    DETECT -->|No anomaly| NORMAL[Mark Healthy / Continue]
    DETECT -->|Anomaly Found| LABEL[Classify Anomaly]

    LABEL --> HIGHCPU[HighCPU]
    LABEL --> HIGHMEM[HighMemory]
    LABEL --> HIGHERR[HighErrorRate]
    LABEL --> CRASH[CrashLoopBackOff]
    LABEL --> OOM[OOMKilled]
    LABEL --> RESTARTS[HighRestarts]

    HIGHCPU --> LLMREQ[Send Context to LLM]
    HIGHMEM --> LLMREQ
    HIGHERR --> LLMREQ
    CRASH --> LLMREQ
    OOM --> LLMREQ
    RESTARTS --> LLMREQ

    LLMREQ --> LLMRESP[LLM Recommendation]
    LLMRESP --> POLICY[Policy Layer Validation]

    POLICY -->|LLM agrees with policy| CONFIRMED[policy_confirmed]
    POLICY -->|LLM unsafe or wrong| OVERRIDE[policy_override]
    POLICY -->|Unsupported or low confidence| BLOCKED[policy_blocked]

    CONFIRMED --> FINAL[Final Decision]
    OVERRIDE --> FINAL
    BLOCKED --> FINAL

    FINAL -->|RESTART| RESTART[Delete Pod]
    FINAL -->|SCALE_UP| SCALE[Increase Replicas]
    FINAL -->|IGNORE| IGNORE[No Action]

    RESTART --> RECOVERY[Wait for Recovery]
    SCALE --> RECOVERY
    IGNORE --> LOG[Log Event]

    RECOVERY --> HEALTH[Check Deployment Health]
    HEALTH -->|Healthy| SUCCESS[recovery_success = true]
    HEALTH -->|Not Healthy / Timeout| FAIL[recovery_success = false]

    SUCCESS --> MTTR[Calculate MTTR]
    FAIL --> MTTR
    MTTR --> LOG[Write healing_log.jsonl]
```

---

## 3. Policy Layer Logic

```mermaid
flowchart TD
    IN[Inputs: Detected Anomaly + Metrics + LLM Decision] --> CHECK1{CrashLoopBackOff?}

    CHECK1 -->|Yes| RESTART1[Final Action: RESTART]
    CHECK1 -->|No| CHECK2{OOMKilled?}

    CHECK2 -->|Yes| RESTART2[Final Action: RESTART]
    CHECK2 -->|No| CHECK3{HighRestarts?}

    CHECK3 -->|Yes| RESTART3[Final Action: RESTART]
    CHECK3 -->|No| CHECK4{HighErrorRate?}

    CHECK4 -->|Yes| RESTART4[Final Action: RESTART]
    CHECK4 -->|No| CHECK5{HighMemory?}

    CHECK5 -->|Yes + Low CPU/Error| RESTART5[Final Action: RESTART]
    CHECK5 -->|Yes + High RPS| SCALE1[Final Action: SCALE_UP]
    CHECK5 -->|No| CHECK6{HighCPU?}

    CHECK6 -->|Yes| SCALE2[Final Action: SCALE_UP]
    CHECK6 -->|No| CHECK7{LLM action allowed?}

    CHECK7 -->|No| BLOCK[Final Action: IGNORE / policy_blocked]
    CHECK7 -->|Yes| CHECK8{LLM confidence >= 0.7?}

    CHECK8 -->|No| LOWCONF[Final Action: IGNORE]
    CHECK8 -->|Yes| ACCEPT[Accept LLM Decision]

    RESTART1 --> SOURCE[Decision Source]
    RESTART2 --> SOURCE
    RESTART3 --> SOURCE
    RESTART4 --> SOURCE
    RESTART5 --> SOURCE
    SCALE1 --> SOURCE
    SCALE2 --> SOURCE

    SOURCE --> CONFIRM{LLM decision equals final action?}
    CONFIRM -->|Yes| PC[policy_confirmed]
    CONFIRM -->|No| PO[policy_override]
```

---

## 4. Experiment Workflow

```mermaid
flowchart LR
    CLEAN[kubeheal clean] --> CONFIG[Set experiment config]
    CONFIG --> LAB[kubeheal lab]
    LAB --> TRAFFIC[Locust generates traffic]
    TRAFFIC --> CHAOS[kubeheal chaos scenario]

    CHAOS --> MEMORY[Memory Stress]
    CHAOS --> CPU[CPU Stress]
    CHAOS --> DELAY[Network Delay]
    CHAOS --> LOSS[Packet Loss]

    MEMORY --> OBSERVE[Observe engine output]
    CPU --> OBSERVE
    DELAY --> OBSERVE
    LOSS --> OBSERVE

    OBSERVE --> HEAL[Healing action executed]
    HEAL --> REPORT[kubeheal report]
    REPORT --> SAVE[Save reports/final_experiments]

    SAVE --> NEXT{More experiments?}
    NEXT -->|Yes| CLEAN
    NEXT -->|No| FINAL[Final Results Summary]
```

---

## 5. Logging and Evaluation Pipeline

```mermaid
flowchart TD
    ENGINE[Self-Healing Engine] --> HLOG[healing_log.jsonl]
    CHAOS[Chaos Script] --> CLOG[chaos_log.jsonl]

    HLOG --> REPORT[kubeheal report]
    CLOG --> REPORT

    REPORT --> EVENTS[healing_events_flat.csv]
    REPORT --> STATSCSV[statistics_report.csv]
    REPORT --> STATSJSON[statistics_report.json]

    EVENTS --> MERGE[merge_final_results.py]
    STATSJSON --> MERGE

    MERGE --> SUMMARYCSV[final_results_summary_fixed.csv]
    MERGE --> SUMMARYMD[final_results_summary_fixed.md]

    SUMMARYMD --> THESIS[Thesis Evaluation Table]
    SUMMARYCSV --> ANALYSIS[Charts / Analysis]
```

---

## 6. Fault Injection to Observed Symptoms Mapping

```mermaid
flowchart TD
    NORMAL[Normal Load] --> NOEVENT[No anomaly events]
    MEMORY[Memory Stress] --> HIGHMEM[HighMemory]
    CPU[CPU Stress] --> HIGHCPU[HighCPU]
    DELAY[Network Delay] --> HIGHERR[HighErrorRate]
    DELAY --> HIGHREST[HighRestarts]
    LOSS[Packet Loss] --> HIGHERR2[HighErrorRate]

    HIGHMEM --> RESTART[RESTART]
    HIGHCPU --> SCALE[SCALE_UP]
    HIGHERR --> RESTART
    HIGHREST --> RESTART
    HIGHERR2 --> RESTART

    RESTART --> RECOVERY[Recovery Check]
    SCALE --> RECOVERY
    NOEVENT --> FP[False Positive Rate = 0%]
```

---

## 7. Compact Architecture for Presentation Slide

```mermaid
flowchart LR
    A[Locust Traffic] --> B[Online Boutique on Kubernetes]
    C[Chaos Mesh Fault Injection] --> B
    B --> D[Istio + Prometheus Metrics]
    D --> E[KubeHeal Engine]
    E --> F[Local LLM via Ollama]
    F --> G[Policy Layer]
    E --> G
    G --> H[RESTART / SCALE_UP / IGNORE]
    H --> B
    E --> I[Healing Logs]
    I --> J[Reports: MTTR, LLM Latency, Success Rate]
```

