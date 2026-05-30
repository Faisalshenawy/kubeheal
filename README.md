# KubeHeal: LLM-Assisted Self-Healing Kubernetes Tool

KubeHeal is a lightweight research prototype for building and evaluating a self-healing Kubernetes system using a local Large Language Model (LLM). The tool monitors Kubernetes microservices, detects anomalies from Prometheus/Istio/Kubernetes signals, asks a local LLM for diagnosis, validates the decision using a policy-aware safety layer, executes Kubernetes remediation actions, and generates reports from structured logs.

This project is part of a Master's research project in Software Engineering about:

> Self-Healing Kubernetes System Using Large Language Models

---

## 1. Project Goal

The goal of this project is to design and evaluate a closed-loop self-healing system for Kubernetes microservices.

The system follows this workflow:

```text
Kubernetes + Istio + Prometheus
          ↓
KubeHeal Monitoring Engine
          ↓
Anomaly Detection
          ↓
LLM Diagnosis
          ↓
Policy-Aware Decision Layer
          ↓
Kubernetes Action
          ↓
Structured Logs + Reports
```

The system does not blindly trust the LLM. The LLM provides diagnosis and reasoning, but the final action is checked by a policy-aware layer before execution.

---

## 2. Main Features

KubeHeal currently supports:

- Continuous Kubernetes monitoring
- Prometheus-based CPU, memory, RPS, and error-rate collection
- Kubernetes pod-state checks such as `CrashLoopBackOff` and `OOMKilled`
- LLM-based diagnosis through local Ollama/DeepSeek
- Policy-aware final action selection
- Kubernetes remediation actions: `RESTART`, `SCALE_UP`, `IGNORE`, and `Cooldown`
- Chaos Mesh fault injection
- Locust traffic generation
- Structured JSONL logging
- Automated statistics report generation
- Kubernetes context guard to avoid running on the wrong cluster
- CLI interface through the `kubeheal` command

---

## 3. Architecture Components

| Component | Role |
|---|---|
| Kubernetes / Kind | Runs the microservices lab |
| Google Online Boutique | Demo microservices application |
| Istio | Provides service-to-service observability |
| Prometheus | Stores metrics used by the engine |
| Chaos Mesh | Injects controlled faults |
| Locust | Generates user traffic |
| Ollama + DeepSeek-R1 | Local LLM diagnosis |
| KubeHeal Engine | Detects anomalies and coordinates healing |
| Policy Layer | Validates or overrides LLM decisions |
| JSON Logs | Stores experiment evidence |
| Report Generator | Produces evaluation summaries |

---

## 4. Project Structure

```text
anomaly-detection/
├── kubeheal/
│   ├── engine.py              # Main self-healing engine
│   └── report.py              # Statistics report generator
│
├── configs/
│   └── config.yaml            # Tool configuration
│
├── scripts/
│   ├── start_lab.sh           # Starts port-forwarding, Locust, dashboards, and engine
│   └── chaos_boutique.sh      # Runs Chaos Mesh scenarios
│
├── logs/
│   ├── healing_log.jsonl      # Self-healing events
│   ├── chaos_events.jsonl     # Fault injection events
│   ├── locust.log             # Locust output
│   └── port-forward-*.log     # Port-forward logs
│
├── reports/
│   ├── statistics_report.csv
│   ├── statistics_report.json
│   └── healing_events_flat.csv
│
├── backups/
├── locustfile.py
├── kubeheal_cli.py
└── README.md
```

---

## 5. Requirements

Recommended environment:

- Ubuntu/Linux
- Python 3.10+
- Kind Kubernetes cluster
- kubectl
- Istio
- Prometheus
- Grafana
- Kiali
- Chaos Mesh
- Locust
- Ollama
- DeepSeek-R1 model through Ollama

Python packages:

```bash
pip install kubernetes requests pandas pyyaml locust
```

Optional packages:

```bash
pip install typer rich
```

---

## 6. Virtual Environment Setup

From the project directory:

```bash
cd ~/anomaly-detection
python3 -m venv .venv
source .venv/bin/activate
pip install kubernetes requests pandas pyyaml locust
```

If your virtual environment is named `venv` instead of `.venv`, activate it using:

```bash
source venv/bin/activate
```

---

## 7. Configuration

The main configuration file is:

```text
configs/config.yaml
```

Example configuration:

```yaml
project:
  name: "KubeHeal"
  description: "LLM-assisted self-healing Kubernetes tool"

kubernetes:
  expected_context: "kind-project2026"
  namespace: "microservices"

prometheus:
  url: "http://localhost:9090"

ollama:
  url: "http://localhost:11434/api/generate"
  model: "deepseek-r1:7b"
  timeout_seconds: 120

thresholds:
  cpu: 0.40
  memory: 0.70
  error_rate: 10.0
  restart_delta: 2

engine:
  scan_interval: 15
  cooldown_seconds: 180
  llm_debounce_seconds: 30
  max_replicas: 5
  high_rps_threshold: 20.0

policy:
  enable_rollback: false
  min_llm_confidence: 0.70
  allowed_actions:
    - RESTART
    - SCALE_UP
    - IGNORE

paths:
  healing_log: "logs/healing_log.jsonl"
  chaos_log: "logs/chaos_events.jsonl"
  locust_file: "locustfile.py"
  reports_dir: "reports"
```

---

## 8. CLI Commands

KubeHeal can be executed using:

```bash
kubeheal <command>
```

If the alias is not configured, use:

```bash
python kubeheal_cli.py <command>
```

### 8.1 Check Tool Status

```bash
kubeheal status
```

This command shows:

- Current Kubernetes context
- Expected Kubernetes context
- Namespace
- Prometheus URL
- LLM model
- Thresholds
- Log paths
- Script/file availability

Example:

```text
KubeHeal Status

Kubernetes:
  Current Context : kind-project2026
  Expected Context: kind-project2026
  Context Status  : OK
  Namespace       : microservices
```

### 8.2 Start the Full Lab

```bash
kubeheal lab
```

This command starts:

- Frontend port-forward
- Kiali port-forward
- Grafana port-forward
- Prometheus port-forward
- Locust
- KubeHeal self-healing engine

Expected URLs:

```text
App        : http://localhost:8080
Locust     : http://localhost:8089
Kiali      : http://localhost:20001/kiali
Grafana    : http://localhost:3000
Prometheus : http://localhost:9090
```

### 8.3 Start Only the Self-Healing Engine

```bash
kubeheal watch
```

This runs the engine only. Use this when port-forwarding and traffic generation are already running.

### 8.4 Run Chaos Experiments

```bash
kubeheal chaos memory
kubeheal chaos cpu
kubeheal chaos delay
kubeheal chaos loss
kubeheal chaos loop
kubeheal chaos cleanup
```

Supported scenarios:

| Command | Fault Type | Target Service |
|---|---|---|
| `memory` | Memory stress | `recommendationservice` |
| `cpu` | CPU stress | `productcatalogservice` |
| `delay` | Network delay | `frontend` |
| `loss` | Packet loss | `cartservice` |
| `loop` | Repeated full cycle | All scenarios |
| `cleanup` | Delete active chaos objects | Chaos Mesh namespace |

### 8.5 Generate Report

```bash
kubeheal report
```

This reads:

```text
logs/healing_log.jsonl
```

and generates:

```text
reports/statistics_report.csv
reports/statistics_report.json
reports/healing_events_flat.csv
```

The report includes:

- Total events
- Anomaly distribution
- LLM decisions
- Final policy decisions
- Policy overrides
- Successful actions
- Failed actions
- Cooldown actions
- Average MTTD
- Min/Max MTTD

---

## 9. Policy-Aware Layer

The policy-aware layer is a safety guard between the LLM and Kubernetes.

The LLM may suggest an action, but KubeHeal validates the action before execution.

Examples:

```text
Detected: HighMemory
LLM says: SCALE_UP
Policy says: RESTART
Final action: RESTART
```

```text
Detected: CrashLoopBackOff
LLM says: IGNORE
Policy says: RESTART
Final action: RESTART
```

```text
Detected: HighErrorRate
Recent action already happened
Policy says: Cooldown
Final action: No new action
```

This prevents unsafe actions, unsupported actions, repeated restarts, blind trust in LLM output, and restart storms.

---

## 10. Detection Signals

KubeHeal uses both resource-level and traffic-level signals.

| Signal | Meaning |
|---|---|
| CPU | CPU usage from Prometheus |
| Memory | Memory usage relative to container limit |
| RPS | Requests per second |
| Error Rate | Percentage of failed requests |
| Restarts | Total container restarts |
| Restart Delta | New restarts since last scan |
| OOMKilled | Container killed due to memory limit |
| CrashLoopBackOff | Pod repeatedly crashes and restarts |

---

## 11. Main Remediation Actions

| Action | Meaning | Used For |
|---|---|---|
| `RESTART` | Delete pod and let Kubernetes recreate it | Memory leak, CrashLoopBackOff, OOMKilled, HighErrorRate |
| `SCALE_UP` | Increase deployment replicas | High CPU / capacity pressure |
| `IGNORE` | No action | Normal state or low-confidence issue |
| `Cooldown` | Temporarily block repeated actions | Prevent restart storms |

---

## 12. Typical Experiment Workflow

### Terminal 1: Start the lab

```bash
cd ~/anomaly-detection
source .venv/bin/activate
kubeheal lab
```

### Terminal 2: Run a fault scenario

```bash
cd ~/anomaly-detection
source .venv/bin/activate
kubeheal chaos memory
```

### Terminal 3: Watch logs

```bash
cd ~/anomaly-detection
tail -f logs/healing_log.jsonl
```

### After the experiment: Generate report

```bash
kubeheal report
```

---

## 13. Evaluation Metrics

The project evaluates the self-healing system using:

| Metric | Meaning |
|---|---|
| MTTD | Mean Time To Detect |
| MTTR | Mean Time To Recover |
| LLM Latency | Time taken by the LLM to respond |
| Success Rate | Percentage of successful healing actions |
| False Positives | Incorrect anomaly detections |
| Policy Override Rate | How often policy changed the LLM decision |
| Action Accuracy | Whether the selected action matches the fault type |

---

## 14. Current Research Status

Current working parts:

- CLI tool structure
- Status command
- Lab startup command
- Self-healing engine
- Config file
- Kubernetes context guard
- Locust integration
- Chaos Mesh integration
- Report generation
- Memory anomaly detection
- High error-rate detection
- Policy-aware decision override
- Deployment-level cooldown

Current/ongoing calibration:

- CPU stress detection tuning
- Traffic baseline cleanup
- Post-healing validation
- Formal repeated evaluation runs

---

## 15. Difference from KubeHealer

KubeHealer is a close practical related tool. It follows a scan-diagnose-fix workflow for Kubernetes using an LLM and Temporal.

KubeHeal differs in the following ways:

| Feature | KubeHealer | KubeHeal |
|---|---|---|
| LLM | Claude API | Local DeepSeek-R1 via Ollama |
| Orchestration | Temporal | Lightweight Python CLI |
| Detection | Pod health states | Prometheus + Istio + Kubernetes states |
| Fault Injection | Demo/chaos support | Chaos Mesh scenarios |
| Policy Safety | Workflow/human approval style | Policy-aware layer + cooldown |
| Evaluation | Workflow traces | JSON logs + statistics reports |
| Goal | Kubernetes debugging/remediation | Master's research self-healing lab |

---

## 16. Important Notes

### Kubernetes Context

KubeHeal expects the project cluster context to be:

```text
kind-project2026
```

The tool includes a context guard to prevent running experiments on the wrong cluster.

Check manually:

```bash
kubectl config current-context
```

Switch manually if needed:

```bash
kubectl config use-context kind-project2026
```

### Logs

Logs are stored in:

```text
logs/
```

Important files:

```text
logs/healing_log.jsonl
logs/chaos_events.jsonl
logs/locust.log
```

### Reports

Reports are stored in:

```text
reports/
```

Important files:

```text
reports/statistics_report.csv
reports/statistics_report.json
reports/healing_events_flat.csv
```

---

## 17. Troubleshooting

### Locust cannot find `locustfile.py`

Make sure this file exists:

```bash
ls -la locustfile.py
```

### Port-forward fails

Check logs:

```bash
cat logs/port-forward-frontend.log
cat logs/port-forward-prometheus.log
```

Check services:

```bash
kubectl get svc -A | grep -E "frontend|kiali|grafana|prometheus"
```

### Wrong Kubernetes cluster

Check:

```bash
kubectl config current-context
```

Switch:

```bash
kubectl config use-context kind-project2026
```

### No report files created

Check output paths in:

```text
kubeheal/report.py
```

Reports should be written to:

```text
reports/
```

### High Locust failures

Common causes:

- Invalid product IDs
- Wrong checkout endpoint
- Too many users
- Active chaos experiment
- Port-forward instability

Recommended baseline:

```text
Users: 20
Spawn rate: 2
```

---

## 18. Future Improvements

Planned improvements:

- Add `kubeheal clean`
- Add `kubeheal scan`
- Add post-healing validation
- Add MTTR calculation from chaos and healing logs
- Add charts for evaluation
- Improve CPU detection calibration
- Add README screenshots
- Package the CLI as an installable Python package

---

## 19. Author

**Faisal**  
Master's Student in Software Engineering  
Project: Self-Healing Kubernetes System Using LLM
