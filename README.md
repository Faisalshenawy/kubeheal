# KubeHeal: LLM-Assisted Self-Healing for Kubernetes

A research prototype that monitors Kubernetes microservices, detects anomalies, asks a **local LLM** for a diagnosis, checks that advice against a **safety policy**, and then applies the fix.

Built for my Professional Master's project in Software Engineering at Cairo University: *Self-Healing Kubernetes System Using Large Language Models*.

> Research prototype for a local lab cluster. Do not run it against a production system.

## How it works

```mermaid
flowchart LR
    A[Prometheus + Istio + pod states] --> B[Anomaly detection]
    B --> C[Local LLM diagnosis]
    C --> D[Policy layer]
    D --> E[Restart / Scale up / Ignore]
    E --> F[Recovery check]
    F --> G[Structured logs and report]
```

## Highlights

- **The LLM is not trusted blindly.** A policy layer confirms, overrides or blocks its decision.
- **Local model** (DeepSeek-R1 through Ollama), so cluster data is not sent to an external API.
- **Safety limits:** deployment cooldown, maximum replica count and a restricted list of actions.
- **Evaluation built in:** fault injection with Chaos Mesh, load with Locust, and a report with detection time, recovery time, LLM latency and success rate.

## Tech stack

Python, Kubernetes (Kind), Istio, Prometheus, Grafana, Kiali, Chaos Mesh, Locust, Ollama. The demo application is Google Online Boutique.

## Repository layout

| Path | Contents |
|---|---|
| `kubeheal/engine.py` | Monitoring, LLM diagnosis, policy layer and healing actions |
| `kubeheal/report.py` | Statistics report from the healing log |
| `kubeheal_cli.py` | Command line interface |
| `scripts/` | Lab start, cleanup and fault injection |
| `configs/config.yaml` | Thresholds and settings |
| `locustfile.py` | Traffic generation |

See the [architecture diagrams](kubeheal_architecture_diagrams.md) for more detail.

## Getting started

You need Linux, Python 3.10+, a Kind cluster with Online Boutique in the `microservices` namespace, Istio, Prometheus, Chaos Mesh and Ollama.

```bash
git clone https://github.com/Faisalshenawy/kubeheal.git
cd kubeheal
python3 -m venv .venv && source .venv/bin/activate
pip install kubernetes requests pandas pyyaml locust
ollama pull deepseek-r1:7b
python kubeheal_cli.py status
```

The helper script `scripts/start_lab.sh` expects the project at `~/anomaly-detection`; change `PROJECT_DIR` if yours is elsewhere.

## Commands

| Command | Purpose |
|---|---|
| `python kubeheal_cli.py status` | Show context and settings |
| `python kubeheal_cli.py lab` | Start port forwards, traffic and the engine |
| `python kubeheal_cli.py watch` | Run the engine only |
| `python kubeheal_cli.py chaos memory` | Inject a fault (`memory`, `cpu`, `delay`, `loss`, `loop`, `cleanup`) |
| `python kubeheal_cli.py clean` | Reset the lab |
| `python kubeheal_cli.py report` | Build the evaluation report |

## Author

Faisal Shenawy
