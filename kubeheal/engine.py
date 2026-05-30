#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║     Self-Healing Kubernetes Engine  —  V3 POLICY-AWARE           ║
║     App     : Google Online Boutique                             ║
║     Model   : deepseek-r1:7b  (via Ollama)                       ║
║     Fixes   : Semaphore | Delta Restarts | Token Limit           ║
║              Dynamic Memory | CrashLoop Detection                ║
║              Policy-Aware Decision Normalization                 ║
║              LLM Latency | MTTR | Recovery Check | Success Rate  ║
║     Author  : Faisal — Master's Thesis                           ║
╚══════════════════════════════════════════════════════════════════╝
"""

import os
import time
import json
import datetime
import threading
import re
import requests
import yaml

from kubernetes import client, config
from concurrent.futures import ThreadPoolExecutor, as_completed
from kubernetes.client.rest import ApiException

# ================================================================
# CONFIGURATION
# ================================================================

PROMETHEUS_URL = "http://localhost:9090"
OLLAMA_API = "http://localhost:11434/api/generate"
NAMESPACE = "microservices"
MODEL_NAME = "deepseek-r1:7b"


def load_config(path="configs/config.yaml"):
    with open(path, "r") as f:
        return yaml.safe_load(f)


CONFIG = load_config()

PROMETHEUS_URL = CONFIG["prometheus"]["url"]
OLLAMA_API = CONFIG["ollama"]["url"]
NAMESPACE = CONFIG["kubernetes"]["namespace"]
MODEL_NAME = CONFIG["ollama"]["model"]

CPU_THRESHOLD = CONFIG["thresholds"]["cpu"]
MEMORY_THRESHOLD = CONFIG["thresholds"]["memory"]
ERROR_RATE_THRESHOLD = CONFIG["thresholds"]["error_rate"]
RESTART_DELTA = CONFIG["thresholds"]["restart_delta"]

SCAN_INTERVAL = CONFIG["engine"]["scan_interval"]
COOLDOWN_SEC = CONFIG["engine"]["cooldown_seconds"]
LLM_DEBOUNCE_SEC = CONFIG["engine"]["llm_debounce_seconds"]
LLM_TIMEOUT_SEC = CONFIG["ollama"]["timeout_seconds"]

LOG_FILE = CONFIG["paths"]["healing_log"]

ALLOWED_ACTIONS = set(CONFIG["policy"]["allowed_actions"])
ENABLE_ROLLBACK = CONFIG["policy"]["enable_rollback"]
MAX_REPLICAS = CONFIG["engine"]["max_replicas"]
MIN_LLM_CONFIDENCE = CONFIG["policy"]["min_llm_confidence"]
HIGH_RPS_THRESHOLD = CONFIG["engine"]["high_rps_threshold"]

# ================================================================
# EXPERIMENT METADATA
# ================================================================
# These values are optional but important for thesis evaluation.
# For false positive calculation, set ground_truth_fault=false during normal-load runs.
# For real MTTD, set fault_start_time when you inject the fault.

EXPERIMENT_ID = CONFIG.get("experiment", {}).get("id", "manual_run")
GROUND_TRUTH_FAULT = CONFIG.get("experiment", {}).get("ground_truth_fault", None)
FAULT_TYPE = CONFIG.get("experiment", {}).get("fault_type", "unknown")
FAULT_START_TIME = CONFIG.get("experiment", {}).get("fault_start_time", None)

RECOVERY_TIMEOUT_SEC = CONFIG.get("engine", {}).get("recovery_timeout_seconds", 120)
RECOVERY_CHECK_SEC = CONFIG.get("engine", {}).get("recovery_check_seconds", 5)

# ================================================================
# SHARED STATE
# ================================================================

recently_healed = {}             # pod -> epoch of last heal
recently_healed_deployment = {}  # deployment -> epoch of last heal
last_llm_consult = {}            # pod -> epoch of last LLM call
detection_times = {}             # pod -> epoch when anomaly first seen
previous_restarts = {}           # pod -> restart count at last scan

state_lock = threading.Lock()
LLM_SEMAPHORE = threading.Semaphore(1)  # only 1 LLM call at a time

# ================================================================
# KUBERNETES CLIENT
# ================================================================

config.load_kube_config()
v1 = client.CoreV1Api()
apps = client.AppsV1Api()

# ================================================================
# BANNER
# ================================================================


def print_banner():
    print(f"""
╔══════════════════════════════════════════════════════════════════╗
║     🛡️  Self-Healing Kubernetes Engine  V3-POLICY                ║
║     Model   : {MODEL_NAME:<47}║
║     App     : Google Online Boutique                             ║
║     Fixes   : Semaphore + Delta Restarts + Policy Layer          ║
║               LLM Latency + MTTR + Recovery Check                ║
║     Author  : Faisal — Master's Thesis                           ║
╚══════════════════════════════════════════════════════════════════╝
""")

# ================================================================
# HELPERS
# ================================================================

BOUTIQUE_SERVICES = {
    "frontend", "cartservice", "productcatalogservice",
    "currencyservice", "paymentservice", "shippingservice",
    "emailservice", "checkoutservice", "recommendationservice",
    "adservice", "redis-cart", "loadgenerator",
}


def get_deployment_name(pod_name: str) -> str:
    for svc in BOUTIQUE_SERVICES:
        if pod_name.startswith(svc):
            return svc

    parts = pod_name.split("-")
    return "-".join(parts[:-2]) if len(parts) > 2 else parts[0]


def strip_think_tags(text: str) -> str:
    """Remove DeepSeek-R1 <think>…</think> chain-of-thought blocks."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def extract_json(text: str) -> dict | None:
    """Robustly pull the first complete JSON object from any LLM output."""
    text = strip_think_tags(text)
    text = re.sub(r"```json|```", "", text).strip()

    start = text.find("{")
    end = text.rfind("}") + 1

    if start != -1 and end > start:
        candidate = text[start:end]

        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            cleaned = re.sub(r",\s*}", "}", candidate)
            try:
                return json.loads(cleaned)
            except Exception:
                pass

    return None


def parse_memory_limit(mem_str: str) -> float:
    """Convert k8s memory string e.g. '256Mi' -> bytes."""
    units = {
        "Ki": 1024,
        "Mi": 1024**2,
        "Gi": 1024**3,
        "K": 1000,
        "M": 1000**2,
        "G": 1000**3,
    }

    for suffix, factor in units.items():
        if mem_str.endswith(suffix):
            return float(mem_str[:-len(suffix)]) * factor

    return float(mem_str)


def parse_iso_time(value: str | None) -> datetime.datetime | None:
    """Parse ISO timestamp safely."""
    if not value:
        return None

    try:
        return datetime.datetime.fromisoformat(value)
    except Exception:
        return None


def iso_now() -> str:
    return datetime.datetime.now().isoformat()

# ================================================================
# METRICS — Kubernetes
# ================================================================


def get_memory_limit_bytes(pod_name: str) -> float:
    """Read actual memory limit from pod spec."""
    try:
        pod = v1.read_namespaced_pod(name=pod_name, namespace=NAMESPACE)
        for container in pod.spec.containers:
            if container.resources and container.resources.limits:
                mem = container.resources.limits.get("memory")
                if mem:
                    return parse_memory_limit(mem)
    except Exception:
        pass

    return 314_572_800.0  # fallback: 300 MiB


def get_pod_status(pod) -> dict:
    """Detect OOMKilled and CrashLoopBackOff from pod status."""
    phase = pod.status.phase or "Unknown"
    restarts = 0
    oom_killed = False
    crash_loop = False

    for cs in (pod.status.container_statuses or []):
        restarts += cs.restart_count

        if cs.last_state and cs.last_state.terminated:
            if cs.last_state.terminated.reason == "OOMKilled":
                oom_killed = True

        if cs.state and cs.state.waiting:
            if "CrashLoopBackOff" in (cs.state.waiting.reason or ""):
                crash_loop = True

    return {
        "phase": phase,
        "restarts": restarts,
        "oom_killed": oom_killed,
        "crash_loop": crash_loop,
    }

# ================================================================
# METRICS — Prometheus
# ================================================================


def _prom_query(query: str) -> list:
    try:
        r = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": query},
            timeout=5,
        )
        r.raise_for_status()
        return r.json()["data"]["result"]
    except Exception:
        return []


def get_cpu_usage(pod_name: str) -> float:
    q = (
        f'sum(rate(container_cpu_usage_seconds_total{{'
        f'pod=~"{pod_name}",namespace="{NAMESPACE}",container!=""}}[2m]))'
    )
    results = _prom_query(q)
    return float(results[0]["value"][1]) if results else 0.0


def get_memory_usage_pct(pod_name: str) -> float:
    limit = get_memory_limit_bytes(pod_name)
    q = (
        f'container_memory_working_set_bytes{{'
        f'pod="{pod_name}",namespace="{NAMESPACE}",'
        f'container!="",container!="POD"}}'
    )
    results = _prom_query(q)

    if results:
        current = max(float(r["value"][1]) for r in results)
        return round((current / limit) * 100, 2)

    return 0.0


def get_istio_metrics(pod_name: str) -> tuple[float, float]:
    workload = get_deployment_name(pod_name)

    rps_q = (
        f'sum(rate(istio_requests_total{{'
        f'destination_workload="{workload}",reporter="destination"}}[1m]))'
    )

    err_q = (
        f'sum(rate(istio_requests_total{{'
        f'destination_workload="{workload}",'
        f'response_code=~"5.*",reporter="destination"}}[1m]))'
    )

    rps_res = _prom_query(rps_q)
    err_res = _prom_query(err_q)

    rps = float(rps_res[0]["value"][1]) if rps_res else 0.0
    eps = float(err_res[0]["value"][1]) if err_res else 0.0

    err_rate = round((eps / rps * 100), 2) if rps > 0 else 0.0
    return round(rps, 4), err_rate


def get_pod_logs(pod_name: str) -> str:
    try:
        return v1.read_namespaced_pod_log(
            name=pod_name,
            namespace=NAMESPACE,
            tail_lines=40,
        )
    except Exception:
        return "Unable to fetch logs."

# ================================================================
# LLM — DeepSeek-R1 via Ollama
# ================================================================

_FALLBACK = {
    "decision": "IGNORE",
    "anomaly_type": "None",
    "confidence": 0.0,
    "root_cause": "LLM error or unparseable response",
    "reasoning": "",
}


def ask_llm(pod_name, cpu, memory, rps, error_rate, status, logs) -> dict:
    deployment = get_deployment_name(pod_name)

    prompt = f"""
You are an expert Site Reliability Engineer analyzing a Kubernetes pod
from the Google Online Boutique microservices application.

=== POD CONTEXT ===
Pod Name   : {pod_name}
Deployment : {deployment}

=== CURRENT METRICS ===
CPU Usage    : {cpu * 100:.1f}%   (alert threshold: {CPU_THRESHOLD * 100:.0f}%)
Memory Usage : {memory:.1f}%      (alert threshold: {MEMORY_THRESHOLD * 100:.0f}%)
Request Rate : {rps} req/s
Error Rate   : {error_rate}%      (alert threshold: {ERROR_RATE_THRESHOLD}%)

=== POD HEALTH ===
Phase        : {status['phase']}
Restart Count: {status['restarts']}
OOMKilled    : {status['oom_killed']}
CrashLoop    : {status['crash_loop']}

=== RECENT LOGS (last 40 lines) ===
{logs}

=== HEALING ACTIONS ===
RESTART  — delete pod, Kubernetes recreates it.
           Use for: OOMKilled, CrashLoopBackOff, memory leaks, high error rate first response.

SCALE_UP — increase replicas by 1.
           Use for: sustained high CPU or high request rate capacity pressure.

ROLLBACK — roll back deployment to previous revision.
           Use only if rollback is supported and bad deployment is confirmed.

IGNORE   — metrics are healthy, no action needed.

=== IMPORTANT DECISION RULES ===
- If CrashLoop is true, choose RESTART.
- If OOMKilled is true, choose RESTART.
- If memory is high but CPU and RPS are low, choose RESTART because this suggests memory leak.
- If error rate is high, choose RESTART as the first safe action.
- Choose SCALE_UP only for high CPU or high RPS/load pressure.
- Output raw JSON only.
- Do not use markdown.
- Do not include ```json fences.
- Keep root_cause and reasoning very short.

=== OUTPUT FORMAT ===
{{
  "decision": "RESTART" or "SCALE_UP" or "ROLLBACK" or "IGNORE",
  "anomaly_type": "HighCPU" or "HighMemory" or "OOMKilled" or "CrashLoopBackOff" or "HighErrorRate" or "None",
  "confidence": 0.0,
  "root_cause": "max 15 words",
  "reasoning": "max 20 words"
}}
"""

    payload = {
        "model": MODEL_NAME,
        "prompt": prompt + "\nCRITICAL: Return one complete raw JSON object only.",
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 1024,
        },
        "keep_alive": -1,
    }

    llm_start_epoch = time.time()
    llm_request_timestamp = iso_now()

    try:
        resp = requests.post(
            OLLAMA_API,
            json=payload,
            timeout=LLM_TIMEOUT_SEC,
        )
        resp.raise_for_status()

        llm_end_epoch = time.time()
        llm_response_timestamp = iso_now()
        llm_latency = round(llm_end_epoch - llm_start_epoch, 3)

        raw = resp.json().get("response", "")
        result = extract_json(raw)

        if result and "decision" in result:
            result["decision"] = str(result.get("decision", "IGNORE")).upper()
            result["_latency_seconds"] = llm_latency
            result["_request_timestamp"] = llm_request_timestamp
            result["_response_timestamp"] = llm_response_timestamp
            result["_raw_response_preview"] = raw[:300]
            return result

        fallback = {**_FALLBACK, "reasoning": raw[:300]}
        fallback["_latency_seconds"] = llm_latency
        fallback["_request_timestamp"] = llm_request_timestamp
        fallback["_response_timestamp"] = llm_response_timestamp
        fallback["_raw_response_preview"] = raw[:300]
        return fallback

    except Exception as exc:
        llm_end_epoch = time.time()
        llm_response_timestamp = iso_now()
        llm_latency = round(llm_end_epoch - llm_start_epoch, 3)

        fallback = {**_FALLBACK, "root_cause": f"LLM error: {exc}"}
        fallback["_latency_seconds"] = llm_latency
        fallback["_request_timestamp"] = llm_request_timestamp
        fallback["_response_timestamp"] = llm_response_timestamp
        fallback["_raw_response_preview"] = ""
        return fallback

# ================================================================
# HEALING ACTIONS
# ================================================================


def action_restart(pod_name: str) -> tuple[bool, str, str]:
    try:
        v1.delete_namespaced_pod(name=pod_name, namespace=NAMESPACE)
        msg = f"Pod {pod_name} deleted successfully"
        print(f"    ✅  RESTART → {msg}")
        return True, "RESTART", msg

    except Exception as exc:
        msg = f"RESTART failed for pod={pod_name}: {exc}"
        print(f"    ❌  {msg}")
        return False, "Failed", msg
# ================================================================
# SCALE-UP ACTION WITH MAX REPLICA GUARD
# ================================================================

def action_scale_up(pod_name: str) -> tuple[bool, str, str]:
    deployment = get_deployment_name(pod_name)

    try:
        dep = apps.read_namespaced_deployment(
            name=deployment,
            namespace=NAMESPACE,
        )

        current = dep.spec.replicas or 1
        new_rep = min(current + 1, MAX_REPLICAS)

        if new_rep == current:
            msg = (
                f"SCALE_UP skipped: {deployment} already at max replicas "
                f"(current={current}, max={MAX_REPLICAS})"
            )
            print(f"    ⚠️  {msg}")
            return False, "MaxReplicasReached", msg

        patch_body = {
            "spec": {
                "replicas": new_rep
            }
        }

        apps.patch_namespaced_deployment(
            name=deployment,
            namespace=NAMESPACE,
            body=patch_body,
        )

        msg = f"{deployment} scaled from {current} to {new_rep} replicas"
        print(f"    ✅  SCALE_UP → {msg}")
        return True, "SCALE_UP", msg

    except Exception as exc:
        msg = f"SCALE_UP failed for deployment={deployment}: {exc}"
        print(f"    ❌  {msg}")
        return False, "Failed", msg
# ================================================================
# POLICY-AWARE DECISION NORMALIZATION
# ================================================================
def decide_final_action(
    detected_anomaly: str,
    metrics: dict,
    llm_result: dict,
) -> tuple[str, str, str]:
    """
    Policy-aware decision normalization.

    Returns:
        final_decision, decision_source, policy_reason
    """

    llm_decision = str(llm_result.get("decision") or "IGNORE").upper()

    try:
        confidence = float(llm_result.get("confidence") or 0.0)
    except Exception:
        confidence = 0.0

    def policy_return(action: str, reason: str):
        source = "policy_confirmed" if llm_decision == action else "policy_override"
        return action, source, reason

    cpu_pct = metrics.get("cpu_pct", 0.0)
    mem_pct = metrics.get("mem_pct", 0.0)
    rps = metrics.get("rps", 0.0)
    error_rate = metrics.get("error_rate", 0.0)
    oom_killed = metrics.get("oom_killed", False)
    crash_loop = metrics.get("crash_loop", False)
    restart_delta = metrics.get("restart_delta", 0)

    # 1. Deterministic Kubernetes states override/confirm LLM.
    if crash_loop or detected_anomaly == "CrashLoopBackOff":
        return policy_return(
            "RESTART",
            "CrashLoopBackOff detected; restart is required",
        )

    if oom_killed or detected_anomaly == "OOMKilled":
        return policy_return(
            "RESTART",
            "OOMKilled detected; restart is required",
        )

    if restart_delta >= RESTART_DELTA or detected_anomaly == "HighRestarts":
        return policy_return(
            "RESTART",
            "New restart spike detected; restart/remediation required",
        )

    # 2. High error rate: restart first.
    if detected_anomaly == "HighErrorRate" or error_rate > ERROR_RATE_THRESHOLD:
        return policy_return(
            "RESTART",
            "High error rate detected; restart is safer than scale-up or rollback",
        )

    # 3. Memory logic.
    if detected_anomaly == "HighMemory" or mem_pct > MEMORY_THRESHOLD * 100:
        if cpu_pct < 50 and error_rate == 0:
            return policy_return(
                "RESTART",
                "High memory without high CPU/errors suggests memory leak or stuck process",
            )

        if rps >= HIGH_RPS_THRESHOLD:
            return policy_return(
                "SCALE_UP",
                "High memory with high request rate suggests capacity pressure",
            )

        return policy_return(
            "RESTART",
            "High memory detected; restart is safer for memory-leak scenario",
        )

    # 4. CPU logic.
    if detected_anomaly == "HighCPU" or cpu_pct > CPU_THRESHOLD * 100:
        return policy_return(
            "SCALE_UP",
            "High CPU detected; scale-up is appropriate",
        )

    # 5. Rollback disabled unless explicitly enabled and implemented.
    if llm_decision == "ROLLBACK" and not ENABLE_ROLLBACK:
        return policy_return(
            "RESTART",
            "Rollback is disabled; using restart as safer first action",
        )

    # 6. Block unsupported LLM decisions.
    if llm_decision not in ALLOWED_ACTIONS:
        return (
            "IGNORE",
            "policy_blocked",
            f"LLM decision {llm_decision} is not in allowed actions",
        )

    # 7. Confidence guard.
    if confidence < MIN_LLM_CONFIDENCE and llm_decision != "IGNORE":
        return (
            "IGNORE",
            "policy_blocked",
            f"LLM confidence {confidence} is below minimum {MIN_LLM_CONFIDENCE}",
        )

    return (
        llm_decision,
        "llm",
        "LLM decision accepted by policy",
    )


# ================================================================
# HEALTH CHECK
# ================================================================


def is_deployment_healthy(deployment: str) -> tuple[bool, dict]:
    """
    Check whether a deployment is healthy after remediation.

    Healthy means:
    - at least one active pod exists
    - all active pods are Running
    - active pods are not CrashLoopBackOff
    - active pods are not OOMKilled
    - active pods have error rate below threshold
    - active pods have memory below threshold
    """

    try:
        pods = v1.list_namespaced_pod(
            namespace=NAMESPACE,
            label_selector=f"app={deployment}",
        ).items

        # Fallback if app label is not available.
        if not pods:
            all_pods = v1.list_namespaced_pod(namespace=NAMESPACE).items
            pods = [
                p for p in all_pods
                if get_deployment_name(p.metadata.name) == deployment
            ]

        if not pods:
            return False, {
                "reason": "No pods found for deployment",
                "deployment": deployment,
            }

        pod_results = []
        active_pods = []
        healthy_pods = 0

        for pod in pods:
            pod_name = pod.metadata.name
            deletion_timestamp = pod.metadata.deletion_timestamp

            # Ignore pods that Kubernetes is already deleting/replacing.
            if deletion_timestamp is not None:
                pod_results.append({
                    "pod": pod_name,
                    "phase": pod.status.phase,
                    "deleting": True,
                    "healthy": False,
                })
                continue

            active_pods.append(pod)

            status = get_pod_status(pod)
            cpu = get_cpu_usage(pod_name)
            mem = get_memory_usage_pct(pod_name)
            rps, err_pct = get_istio_metrics(pod_name)

            pod_healthy = (
                pod.status.phase == "Running"
                and not status["crash_loop"]
                and not status["oom_killed"]
                and err_pct <= ERROR_RATE_THRESHOLD
                and mem <= MEMORY_THRESHOLD * 100
            )

            if pod_healthy:
                healthy_pods += 1

            pod_results.append({
                "pod": pod_name,
                "phase": pod.status.phase,
                "deleting": False,
                "cpu_pct": round(cpu * 100, 2),
                "mem_pct": mem,
                "rps": rps,
                "error_rate": err_pct,
                "restarts": status["restarts"],
                "oom_killed": status["oom_killed"],
                "crash_loop": status["crash_loop"],
                "healthy": pod_healthy,
            })

        # Stricter than the previous version:
        # all active pods must be healthy, not just one pod.
        healthy = len(active_pods) > 0 and healthy_pods == len(active_pods)

        return healthy, {
            "deployment": deployment,
            "healthy_pods": healthy_pods,
            "active_pods": len(active_pods),
            "total_pods_including_deleting": len(pods),
            "pods": pod_results,
        }

    except Exception as exc:
        return False, {
            "reason": f"Health check failed: {exc}",
            "deployment": deployment,
        }

# ================================================================
# RECOVERY WAIT LOOP
# ================================================================


def wait_for_recovery(
    deployment: str,
    timeout_sec: int = RECOVERY_TIMEOUT_SEC,
) -> tuple[bool, str | None, dict]:
    """
    Wait until the deployment becomes healthy or timeout is reached.

    Returns:
        success, recovery_timestamp, recovery_metrics
    """

    start = time.time()
    last_metrics = {}

    while time.time() - start <= timeout_sec:
        healthy, metrics = is_deployment_healthy(deployment)
        last_metrics = metrics

        if healthy:
            return True, iso_now(), metrics

        time.sleep(RECOVERY_CHECK_SEC)

    return False, None, last_metrics

# ================================================================
# HEALING EXECUTION
# ================================================================

def execute_healing(pod_name: str, decision: str) -> tuple[str, str]:
    now = time.time()
    deployment = get_deployment_name(pod_name)

    with state_lock:
        last = recently_healed_deployment.get(deployment, 0)
        if (now - last) < COOLDOWN_SEC:
            remaining = int(COOLDOWN_SEC - (now - last))
            msg = f"Deployment cooldown: {remaining}s left for {deployment}"
            print(f"    ⏳  {msg}")
            return "Cooldown", msg

    if decision == "RESTART":
        success, action_status, action_reason = action_restart(pod_name)

    elif decision == "SCALE_UP":
        success, action_status, action_reason = action_scale_up(pod_name)

    elif decision == "IGNORE":
        return "None", "No healing action required"

    else:
        return "Failed", f"Unsupported decision: {decision}"

    if success:
        with state_lock:
            recently_healed[pod_name] = now
            recently_healed_deployment[deployment] = now

    return action_status, action_reason
# ================================================================
# LOGGING
# ================================================================


def log_event(entry: dict):
    log_dir = os.path.dirname(LOG_FILE)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    with open(LOG_FILE, "a") as fh:
        fh.write(json.dumps(entry) + "\n")

# ================================================================
# PER-POD ANALYSIS
# ================================================================

_SKIP_PREFIXES = (
    "kube-", "coredns", "kindnet", "local-path",
    "etcd", "kube-proxy", "kube-apiserver",
    "kube-controller", "kube-scheduler", "loadgenerator",
)


def analyze_pod(pod) -> None:
    name = pod.metadata.name

    if any(name.startswith(p) for p in _SKIP_PREFIXES):
        return

    # ---- collect metrics ----
    status = get_pod_status(pod)
    cpu = get_cpu_usage(name)
    mem = get_memory_usage_pct(name)
    rps, err_pct = get_istio_metrics(name)

    # Delta restarts: only count NEW restarts since last scan.
    with state_lock:
        restart_delta = status["restarts"] - previous_restarts.get(name, status["restarts"])
        previous_restarts[name] = status["restarts"]

    print(
        f"  📊 {name:<50} "
        f"CPU={cpu * 100:5.1f}%  MEM={mem:5.1f}%  "
        f"RPS={rps:7.2f}  Err={err_pct:5.1f}%  "
        f"R={status['restarts']}  ΔR={restart_delta}"
        + ("  💀OOM" if status["oom_killed"] else "")
        + ("  🔄CRASH" if status["crash_loop"] else "")
    )

    # ---- trigger conditions ----
    anomaly = (
        cpu > CPU_THRESHOLD
        or mem > MEMORY_THRESHOLD * 100
        or err_pct > ERROR_RATE_THRESHOLD
        or status["oom_killed"]
        or status["crash_loop"]
        or restart_delta >= RESTART_DELTA
    )

    if not anomaly:
        with state_lock:
            detection_times.pop(name, None)
        return

    print(
        f"  🚨 Anomaly triggered for {name}: "
        f"cpu={cpu:.3f}>{CPU_THRESHOLD}, "
        f"mem={mem:.1f}>{MEMORY_THRESHOLD * 100}, "
        f"err={err_pct}>{ERROR_RATE_THRESHOLD}, "
        f"oom={status['oom_killed']}, "
        f"crash={status['crash_loop']}, "
        f"restart_delta={restart_delta}>={RESTART_DELTA}"
    )

    # ---- Track first detection for MTTD ----
    now = time.time()
    detection_timestamp = iso_now()

    with state_lock:
        detection_times.setdefault(name, now)
        first_detection_epoch = detection_times[name]

        last_llm_time = last_llm_consult.get(name, 0)

        if (now - last_llm_time) < LLM_DEBOUNCE_SEC:
            remaining = int(LLM_DEBOUNCE_SEC - (now - last_llm_time))
            print(f"  ⏳ LLM debounce active for {name}: {remaining}s remaining")
            return

        last_llm_consult[name] = now

    # If FAULT_START_TIME is provided, calculate real MTTD.
    # Otherwise, calculate time since the engine first observed the anomaly.
    fault_start_dt = parse_iso_time(FAULT_START_TIME)
    detection_dt = parse_iso_time(detection_timestamp)

    if fault_start_dt and detection_dt:
        mttd = round((detection_dt - fault_start_dt).total_seconds(), 2)
        mttd_source = "fault_start_time"
    else:
        mttd = round(now - first_detection_epoch, 2)
        mttd_source = "first_engine_detection"

    # ---- label the anomaly ----
    detected_anomaly = "None"

    if cpu > CPU_THRESHOLD:
        detected_anomaly = "HighCPU"

    if mem > MEMORY_THRESHOLD * 100:
        detected_anomaly = "HighMemory"

    if status["oom_killed"]:
        detected_anomaly = "OOMKilled"

    if status["crash_loop"]:
        detected_anomaly = "CrashLoopBackOff"

    if err_pct > ERROR_RATE_THRESHOLD:
        detected_anomaly = "HighErrorRate"

    if restart_delta >= RESTART_DELTA:
        detected_anomaly = "HighRestarts"

    print(f"\n  ⚠️  [{detected_anomaly}] on {name} — consulting {MODEL_NAME} …")

    logs = get_pod_logs(name)

    print(f"  🧠 Waiting for LLM slot for {name}...")

    # Only 1 LLM call at a time.
    with LLM_SEMAPHORE:
        print(f"  🧠 Sending prompt to LLM for {name}...")
        result = ask_llm(name, cpu, mem, rps, err_pct, status, logs)
        print(
            f"  🧠 LLM response received for {name}: "
            f"{result.get('decision')} in {result.get('_latency_seconds')}s"
        )

    metrics_for_policy = {
        "cpu_pct": round(cpu * 100, 2),
        "mem_pct": mem,
        "rps": rps,
        "error_rate": err_pct,
        "restarts": status["restarts"],
        "restart_delta": restart_delta,
        "oom_killed": status["oom_killed"],
        "crash_loop": status["crash_loop"],
    }

    final_decision, decision_source, policy_reason = decide_final_action(
        detected_anomaly=detected_anomaly,
        metrics=metrics_for_policy,
        llm_result=result,
    )

    # ============================================================
    # Get deployment name for cooldown and health checks
    # ============================================================
    deployment = get_deployment_name(name)
    action = "None"
    action_reason = None
    action_start_timestamp = None
    action_end_timestamp = None

    action_executed = False
    recovery_success = False
    recovery_timestamp = None
    mttr_seconds = None
    recovery_metrics = None

    if final_decision not in ("IGNORE", None, ""):
        action_start_timestamp = iso_now()

        action, action_reason = execute_healing(name, final_decision)

        action_end_timestamp = iso_now()

        # Action execution succeeded only if real healing action was performed

        action_executed = action in ("RESTART", "SCALE_UP")
         # Recovery success must be measured after the action, not just action execution success.
        if action_executed:
          recovery_success, recovery_timestamp, recovery_metrics = wait_for_recovery(deployment)

          if recovery_timestamp:
             recovery_dt = parse_iso_time(recovery_timestamp)
             detection_dt = parse_iso_time(detection_timestamp)
 
             if recovery_dt and detection_dt:
                mttr_seconds = round((recovery_dt - detection_dt).total_seconds(), 2)

        else:
           recovery_success = False



    false_positive = False
    if GROUND_TRUTH_FAULT is False and detected_anomaly != "None":
        false_positive = True

    # ---- log the event ----
    event = {
        "experiment_id": EXPERIMENT_ID,
        "timestamp": iso_now(),

        "ground_truth_fault": GROUND_TRUTH_FAULT,
        "fault_type": FAULT_TYPE,
        "fault_start_time": FAULT_START_TIME,

        "pod": name,
        "deployment": deployment,
        "detected_anomaly": detected_anomaly,

        "detection_timestamp": detection_timestamp,

        "metrics_before_healing": metrics_for_policy,

        "llm": {
            "decision": result.get("decision"),
            "anomaly_type": result.get("anomaly_type"),
            "confidence": result.get("confidence"),
            "root_cause": result.get("root_cause"),
            "reasoning": result.get("reasoning"),
            "latency_seconds": result.get("_latency_seconds"),
            "request_timestamp": result.get("_request_timestamp"),
            "response_timestamp": result.get("_response_timestamp"),
            "raw_response_preview": result.get("_raw_response_preview"),
        },

        "final_decision": final_decision,
        "decision_source": decision_source,
        "policy_reason": policy_reason,

        "action_taken": action,
        "action_reason": action_reason,
        "action_start_time": action_start_timestamp,
        "action_end_time": action_end_timestamp,

        "recovery_timestamp": recovery_timestamp,
        "metrics_after_healing": recovery_metrics,

        "mttd_seconds": mttd,
        "mttd_source": mttd_source,
        "mttr_seconds": mttr_seconds,

        "action_executed": action_executed,
        "recovery_success": recovery_success,
        "success": recovery_success,
        "false_positive": false_positive,
    }

    log_event(event)

    icon = {
        "RESTART": "🔄",
        "SCALE_UP": "📈",
        "ROLLBACK": "⏪",
        "IGNORE": "✅",
    }.get(final_decision, "❓")

    print(
        f"  {icon} LLM Decision   : {result.get('decision')}\n"
        f"     Final Decision : {final_decision}\n"
        f"     Source         : {decision_source}\n"
        f"     Policy Reason  : {policy_reason}\n"
        f"     Anomaly        : {result.get('anomaly_type')}\n"
        f"     Confidence     : {result.get('confidence')}\n"
        f"     Root Cause     : {result.get('root_cause')}\n"
        f"     Action Done    : {action}\n"
        f"     Action Reason  : {action_reason}\n"
        f"     LLM Latency    : {result.get('_latency_seconds')}s\n"
        f"     MTTD           : {mttd}s ({mttd_source})\n"
        f"     MTTR           : {mttr_seconds}s\n"
        f"     False Positive : {false_positive}\n"
        f"     Action Executed : {action_executed}\n"
        f"     Recovery Success: {recovery_success}\n"
        f"     Success         : {recovery_success}\n")

# ================================================================
# MAIN LOOP
# ================================================================


def main():
    print_banner()
    cycle = 0

    while True:
        cycle += 1
        ts = datetime.datetime.now().strftime("%H:%M:%S")

        print(f"\n{'═' * 70}")
        print(f"  🔁  Scan Cycle #{cycle}  |  {ts}  |  namespace: {NAMESPACE}")
        print(f"{'═' * 70}")

        try:
            pods = v1.list_namespaced_pod(NAMESPACE)

            # Parallel pod scanning; LLM calls are still serialized by semaphore.
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {
                    pool.submit(analyze_pod, pod): pod.metadata.name
                    for pod in pods.items
                }

                for fut in as_completed(futures):
                    try:
                        fut.result()
                    except Exception as exc:
                        print(f"  ❌  Error on {futures[fut]}: {exc}")

        except Exception as exc:
            print(f"  ❌  Scan error: {exc}")

        print(f"\n  ⏱️   Next scan in {SCAN_INTERVAL}s …")
        time.sleep(SCAN_INTERVAL)


if __name__ == "__main__":
    main()
