#!/usr/bin/env python3
"""
statistics_report_generator_updated.py

Generate statistics from logs/healing_log.jsonl for the Self-Healing Kubernetes Engine.

Updated for the latest V3 policy-aware log format:
- experiment_id, fault_type, ground_truth_fault, fault_start_time
- metrics_before_healing instead of old metrics
- llm.latency_seconds
- final_decision, decision_source, policy_reason
- action_taken: RESTART, SCALE_UP, Cooldown, Failed, MaxReplicasReached, None
- action_reason
- action_executed
- recovery_success / success
- false_positive
- mttd_seconds, mttd_source
- mttr_seconds

Important definitions used by this report:
- Executed healing action: action_taken is RESTART or SCALE_UP.
- Successful recovery: recovery_success is True.
- Cooldown is counted as SKIPPED, not as a failed recovery.
- MaxReplicasReached is counted as POLICY-LIMITED, not as Kubernetes/API failure.
- Failed is counted as a real failed execution.
"""

import json
import os
from datetime import datetime
from typing import Any, Dict, List

import pandas as pd

# ================================================================
# CONFIGURATION
# ================================================================
LOG_FILE = "logs/healing_log.jsonl"

OUTPUT_CSV = "reports/statistics_report.csv"
OUTPUT_JSON = "reports/statistics_report.json"
OUTPUT_EVENTS_CSV = "reports/healing_events_flat.csv"


# ================================================================
# HELPERS
# ================================================================
def safe_get(data: Dict[str, Any], path: str, default: Any = None) -> Any:
    """Safely read nested dictionary values using dot notation."""
    current = data

    for key in path.split("."):
        if not isinstance(current, dict):
            return default

        current = current.get(key)

        if current is None:
            return default

    return current


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    """Read a JSONL file and skip invalid/empty lines."""
    rows: List[Dict[str, Any]] = []

    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    with open(path, "r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            line = line.strip()

            if not line:
                continue

            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"Skipped invalid JSON line: {line_number}")

    return rows


def pct(numerator: int | float, denominator: int | float) -> float:
    """Calculate percentage safely."""
    if denominator == 0:
        return 0.0

    return round((numerator / denominator) * 100, 2)


def mean_or_zero(series: pd.Series) -> float:
    values = pd.to_numeric(series, errors="coerce").dropna()
    if values.empty:
        return 0.0
    return round(values.mean(), 2)


def min_or_zero(series: pd.Series) -> float:
    values = pd.to_numeric(series, errors="coerce").dropna()
    if values.empty:
        return 0.0
    return round(values.min(), 2)


def max_or_zero(series: pd.Series) -> float:
    values = pd.to_numeric(series, errors="coerce").dropna()
    if values.empty:
        return 0.0
    return round(values.max(), 2)


def bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).lower() in {"true", "1", "yes", "y"}


def flatten_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Convert one healing log event into a flat row suitable for pandas/CSV."""

    # New logs use metrics_before_healing. Older logs may still use metrics.
    metrics = event.get("metrics_before_healing") or event.get("metrics") or {}

    return {
        # Experiment metadata.
        "experiment_id": event.get("experiment_id"),
        "fault_type": event.get("fault_type"),
        "ground_truth_fault": event.get("ground_truth_fault"),
        "fault_start_time": event.get("fault_start_time"),

        # Main timestamps.
        "timestamp": event.get("timestamp"),
        "detection_timestamp": event.get("detection_timestamp"),
        "action_start_time": event.get("action_start_time"),
        "action_end_time": event.get("action_end_time"),
        "recovery_timestamp": event.get("recovery_timestamp"),

        # Target.
        "pod": event.get("pod"),
        "deployment": event.get("deployment"),

        # Detection result from the deterministic detector.
        "detected_anomaly": event.get("detected_anomaly", "None"),

        # Metrics before healing.
        "cpu_pct": metrics.get("cpu_pct", 0.0),
        "mem_pct": metrics.get("mem_pct", 0.0),
        "rps": metrics.get("rps", 0.0),
        "error_rate": metrics.get("error_rate", 0.0),
        "restarts": metrics.get("restarts", 0),
        "restart_delta": metrics.get("restart_delta", 0),
        "oom_killed": metrics.get("oom_killed", False),
        "crash_loop": metrics.get("crash_loop", False),

        # LLM output.
        "llm_decision": safe_get(event, "llm.decision", "None"),
        "llm_anomaly_type": safe_get(event, "llm.anomaly_type", "None"),
        "llm_confidence": safe_get(event, "llm.confidence", 0.0),
        "llm_root_cause": safe_get(event, "llm.root_cause", ""),
        "llm_reasoning": safe_get(event, "llm.reasoning", ""),
        "llm_latency_seconds": safe_get(event, "llm.latency_seconds", None),

        # Policy-aware final output.
        "final_decision": event.get("final_decision", safe_get(event, "llm.decision", "None")),
        "decision_source": event.get("decision_source", "unknown"),
        "policy_reason": event.get("policy_reason", ""),

        # Execution output.
        "action_taken": event.get("action_taken", "None"),
        "action_reason": event.get("action_reason", ""),
        "action_executed": bool_value(event.get("action_executed", False)),
        "recovery_success": bool_value(event.get("recovery_success", event.get("success", False))),
        "success": bool_value(event.get("success", event.get("recovery_success", False))),
        "false_positive": bool_value(event.get("false_positive", False)),

        # Timing metrics.
        "mttd_seconds": event.get("mttd_seconds", None),
        "mttd_source": event.get("mttd_source", "unknown"),
        "mttr_seconds": event.get("mttr_seconds", None),
    }


# ================================================================
# MAIN REPORT
# ================================================================
def main() -> None:
    print("Generating updated statistics report for healing_log.jsonl...")

    try:
        raw_events = read_jsonl(LOG_FILE)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        print("Make sure you run this script from the project root folder.")
        return

    if not raw_events:
        print("ERROR: No valid events found in healing_log.jsonl")
        return

    flat_events = [flatten_event(event) for event in raw_events]
    df = pd.DataFrame(flat_events)

    # Convert timestamps.
    for col in [
        "timestamp",
        "detection_timestamp",
        "action_start_time",
        "action_end_time",
        "recovery_timestamp",
        "fault_start_time",
    ]:
        df[col] = pd.to_datetime(df[col], errors="coerce")

    # Numeric conversions.
    numeric_cols = [
        "cpu_pct",
        "mem_pct",
        "rps",
        "error_rate",
        "restarts",
        "restart_delta",
        "llm_confidence",
        "llm_latency_seconds",
        "mttd_seconds",
        "mttr_seconds",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    valid_time_df = df.dropna(subset=["timestamp"])

    # ============================================================
    # BASIC COUNTS
    # ============================================================
    total_events = len(df)
    anomalies_detected = int((df["detected_anomaly"].fillna("None") != "None").sum())

    unique_pods = int(df["pod"].nunique())
    unique_deployments = int(df["deployment"].nunique())
    unique_experiments = int(df["experiment_id"].nunique())

    affected_pods = int(df.loc[df["detected_anomaly"] != "None", "pod"].nunique())
    affected_deployments = int(df.loc[df["detected_anomaly"] != "None", "deployment"].nunique())

    # ============================================================
    # DECISIONS
    # ============================================================
    restart_final_decisions = int((df["final_decision"] == "RESTART").sum())
    scale_up_final_decisions = int((df["final_decision"] == "SCALE_UP").sum())
    ignore_final_decisions = int((df["final_decision"] == "IGNORE").sum())

    llm_restart_decisions = int((df["llm_decision"] == "RESTART").sum())
    llm_scale_up_decisions = int((df["llm_decision"] == "SCALE_UP").sum())
    llm_ignore_decisions = int((df["llm_decision"] == "IGNORE").sum())

    policy_overrides = int((df["decision_source"] == "policy_override").sum())
    policy_confirmed = int((df["decision_source"] == "policy_confirmed").sum())
    policy_blocks = int((df["decision_source"] == "policy_blocked").sum())
    llm_accepted = int((df["decision_source"] == "llm").sum())

    # ============================================================
    # ACTIONS AND OUTCOMES
    # ============================================================
    successful_restarts = int(((df["action_taken"] == "RESTART") & (df["recovery_success"])).sum())
    successful_scaleups = int(((df["action_taken"] == "SCALE_UP") & (df["recovery_success"])).sum())
    successful_recoveries = int(df["recovery_success"].sum())

    executed_restarts = int((df["action_taken"] == "RESTART").sum())
    executed_scaleups = int((df["action_taken"] == "SCALE_UP").sum())
    executed_actions = int(df["action_executed"].sum())

    cooldown_actions = int((df["action_taken"] == "Cooldown").sum())
    failed_actions = int((df["action_taken"] == "Failed").sum())
    max_replica_limited_actions = int((df["action_taken"] == "MaxReplicasReached").sum())
    no_actions = int((df["action_taken"] == "None").sum())

    # A remediation opportunity is an event where final decision wanted action.
    remediation_opportunities = int(df["final_decision"].isin(["RESTART", "SCALE_UP"]).sum())

    # Cooldown is skipped by policy, not failure. MaxReplicasReached is policy-limited.
    skipped_by_policy = cooldown_actions + max_replica_limited_actions

    # Real execution failures are failed Kubernetes/API actions.
    real_execution_failures = failed_actions

    # ============================================================
    # FALSE POSITIVES
    # ============================================================
    false_positives = int(df["false_positive"].sum())
    normal_events = int((df["ground_truth_fault"] == False).sum())  # noqa: E712
    normal_anomaly_events = int(((df["ground_truth_fault"] == False) & (df["detected_anomaly"] != "None")).sum())  # noqa: E712

    # ============================================================
    # RATES
    # ============================================================
    anomaly_detection_rate = pct(anomalies_detected, total_events)
    recovery_success_rate = pct(successful_recoveries, executed_actions)
    remediation_success_rate = pct(successful_recoveries, remediation_opportunities)
    action_execution_rate = pct(executed_actions, remediation_opportunities)

    restart_success_rate = pct(successful_restarts, executed_restarts)
    scale_up_success_rate = pct(successful_scaleups, executed_scaleups)

    policy_override_rate = pct(policy_overrides, total_events)
    policy_confirmed_rate = pct(policy_confirmed, total_events)
    cooldown_rate = pct(cooldown_actions, remediation_opportunities)
    max_replica_limited_rate = pct(max_replica_limited_actions, remediation_opportunities)
    false_positive_rate = pct(false_positives, normal_events)

    # ============================================================
    # TIME ANALYSIS
    # ============================================================
    if len(valid_time_df) >= 2:
        time_span_seconds = (
            valid_time_df["timestamp"].max() - valid_time_df["timestamp"].min()
        ).total_seconds()
    else:
        time_span_seconds = 0

    time_span_minutes = round(time_span_seconds / 60, 2)
    events_per_minute = round(total_events / time_span_minutes, 2) if time_span_minutes > 0 else 0

    # MTTD: separate real MTTD from first_engine_detection approximation.
    real_mttd_df = df[(df["mttd_source"] == "fault_start_time") & df["mttd_seconds"].notna()]
    approx_mttd_df = df[(df["mttd_source"] != "fault_start_time") & df["mttd_seconds"].notna()]

    successful_mttr_df = df[df["recovery_success"] & df["mttr_seconds"].notna()]
    llm_latency_df = df[df["llm_latency_seconds"].notna()]

    # ============================================================
    # DISTRIBUTIONS
    # ============================================================
    anomaly_distribution = df["detected_anomaly"].value_counts(dropna=False).to_dict()
    final_decision_distribution = df["final_decision"].value_counts(dropna=False).to_dict()
    llm_decision_distribution = df["llm_decision"].value_counts(dropna=False).to_dict()
    action_distribution = df["action_taken"].value_counts(dropna=False).to_dict()
    deployment_distribution = df["deployment"].value_counts(dropna=False).to_dict()
    decision_source_distribution = df["decision_source"].value_counts(dropna=False).to_dict()
    fault_type_distribution = df["fault_type"].value_counts(dropna=False).to_dict()
    mttd_source_distribution = df["mttd_source"].value_counts(dropna=False).to_dict()

    # ============================================================
    # BUILD REPORT
    # ============================================================
    statistics = {
        "report_timestamp": datetime.now().isoformat(),
        "input_file": LOG_FILE,

        "overall": {
            "total_events": int(total_events),
            "time_span_minutes": time_span_minutes,
            "events_per_minute": events_per_minute,
            "unique_experiments": unique_experiments,
            "unique_pods": unique_pods,
            "unique_deployments": unique_deployments,
        },

        "experiment_metadata": {
            "fault_type_distribution": fault_type_distribution,
            "ground_truth_fault_true": int((df["ground_truth_fault"] == True).sum()),  # noqa: E712
            "ground_truth_fault_false": int((df["ground_truth_fault"] == False).sum()),  # noqa: E712
        },

        "anomaly_detection": {
            "total_anomalies_detected": anomalies_detected,
            "anomaly_detection_rate_percent": anomaly_detection_rate,
            "affected_pods": affected_pods,
            "affected_deployments": affected_deployments,
            "distribution": anomaly_distribution,
        },

        "llm_decisions": {
            "restart": llm_restart_decisions,
            "scale_up": llm_scale_up_decisions,
            "ignore": llm_ignore_decisions,
            "distribution": llm_decision_distribution,
        },

        "final_policy_decisions": {
            "restart": restart_final_decisions,
            "scale_up": scale_up_final_decisions,
            "ignore": ignore_final_decisions,
            "distribution": final_decision_distribution,
        },

        "policy_layer": {
            "policy_overrides": policy_overrides,
            "policy_confirmed": policy_confirmed,
            "policy_blocks": policy_blocks,
            "llm_accepted": llm_accepted,
            "policy_override_rate_percent": policy_override_rate,
            "policy_confirmed_rate_percent": policy_confirmed_rate,
            "distribution": decision_source_distribution,
        },

        "healing_actions": {
            "remediation_opportunities": remediation_opportunities,
            "executed_actions": executed_actions,
            "successful_recoveries": successful_recoveries,
            "executed_restarts": executed_restarts,
            "executed_scaleups": executed_scaleups,
            "successful_restarts": successful_restarts,
            "successful_scaleups": successful_scaleups,
            "cooldown_actions": cooldown_actions,
            "max_replica_limited_actions": max_replica_limited_actions,
            "failed_actions": failed_actions,
            "no_actions": no_actions,
            "skipped_by_policy": skipped_by_policy,
            "real_execution_failures": real_execution_failures,
            "action_execution_rate_percent": action_execution_rate,
            "recovery_success_rate_percent": recovery_success_rate,
            "remediation_success_rate_percent": remediation_success_rate,
            "restart_success_rate_percent": restart_success_rate,
            "scale_up_success_rate_percent": scale_up_success_rate,
            "cooldown_rate_percent": cooldown_rate,
            "max_replica_limited_rate_percent": max_replica_limited_rate,
            "distribution": action_distribution,
        },

        "false_positives": {
            "false_positives": false_positives,
            "normal_events": normal_events,
            "normal_anomaly_events": normal_anomaly_events,
            "false_positive_rate_percent": false_positive_rate,
        },

        "timing": {
            "average_llm_latency_seconds": mean_or_zero(llm_latency_df["llm_latency_seconds"]),
            "min_llm_latency_seconds": min_or_zero(llm_latency_df["llm_latency_seconds"]),
            "max_llm_latency_seconds": max_or_zero(llm_latency_df["llm_latency_seconds"]),

            "average_mttr_seconds_successful_recoveries": mean_or_zero(successful_mttr_df["mttr_seconds"]),
            "min_mttr_seconds_successful_recoveries": min_or_zero(successful_mttr_df["mttr_seconds"]),
            "max_mttr_seconds_successful_recoveries": max_or_zero(successful_mttr_df["mttr_seconds"]),

            "average_real_mttd_seconds": mean_or_zero(real_mttd_df["mttd_seconds"]),
            "min_real_mttd_seconds": min_or_zero(real_mttd_df["mttd_seconds"]),
            "max_real_mttd_seconds": max_or_zero(real_mttd_df["mttd_seconds"]),
            "real_mttd_samples": int(len(real_mttd_df)),

            "average_approx_mttd_seconds": mean_or_zero(approx_mttd_df["mttd_seconds"]),
            "approx_mttd_samples": int(len(approx_mttd_df)),
            "mttd_source_distribution": mttd_source_distribution,
        },

        "deployment_distribution": deployment_distribution,
    }

    # ============================================================
    # FLAT CSV SUMMARY
    # ============================================================
    metrics_list = [
        ("Total Events Analyzed", total_events, "count"),
        ("Time Span", time_span_minutes, "minutes"),
        ("Events per Minute", events_per_minute, "events/min"),
        ("Unique Experiments", unique_experiments, "count"),

        ("Total Anomalies Detected", anomalies_detected, "count"),
        ("Anomaly Detection Rate", anomaly_detection_rate, "%"),
        ("Affected Pods", affected_pods, "count"),
        ("Affected Deployments", affected_deployments, "count"),

        ("LLM RESTART Decisions", llm_restart_decisions, "count"),
        ("LLM SCALE_UP Decisions", llm_scale_up_decisions, "count"),
        ("LLM IGNORE Decisions", llm_ignore_decisions, "count"),

        ("Final RESTART Decisions", restart_final_decisions, "count"),
        ("Final SCALE_UP Decisions", scale_up_final_decisions, "count"),
        ("Final IGNORE Decisions", ignore_final_decisions, "count"),

        ("Policy Overrides", policy_overrides, "count"),
        ("Policy Confirmed", policy_confirmed, "count"),
        ("Policy Blocks", policy_blocks, "count"),
        ("LLM Accepted by Policy", llm_accepted, "count"),
        ("Policy Override Rate", policy_override_rate, "%"),
        ("Policy Confirmed Rate", policy_confirmed_rate, "%"),

        ("Remediation Opportunities", remediation_opportunities, "count"),
        ("Executed Actions", executed_actions, "count"),
        ("Successful Recoveries", successful_recoveries, "count"),
        ("Executed Restarts", executed_restarts, "count"),
        ("Executed Scale Ups", executed_scaleups, "count"),
        ("Successful Restarts", successful_restarts, "count"),
        ("Successful Scale Ups", successful_scaleups, "count"),
        ("Cooldown Actions", cooldown_actions, "count"),
        ("Max Replicas Reached", max_replica_limited_actions, "count"),
        ("Failed Actions", failed_actions, "count"),
        ("No Actions", no_actions, "count"),
        ("Skipped by Policy", skipped_by_policy, "count"),

        ("Action Execution Rate", action_execution_rate, "%"),
        ("Recovery Success Rate", recovery_success_rate, "%"),
        ("Remediation Success Rate", remediation_success_rate, "%"),
        ("Restart Success Rate", restart_success_rate, "%"),
        ("Scale Up Success Rate", scale_up_success_rate, "%"),
        ("Cooldown Rate", cooldown_rate, "%"),
        ("Max Replica Limited Rate", max_replica_limited_rate, "%"),

        ("False Positives", false_positives, "count"),
        ("Normal Events", normal_events, "count"),
        ("False Positive Rate", false_positive_rate, "%"),

        ("Average LLM Latency", statistics["timing"]["average_llm_latency_seconds"], "seconds"),
        ("Minimum LLM Latency", statistics["timing"]["min_llm_latency_seconds"], "seconds"),
        ("Maximum LLM Latency", statistics["timing"]["max_llm_latency_seconds"], "seconds"),

        ("Average MTTR Successful Recoveries", statistics["timing"]["average_mttr_seconds_successful_recoveries"], "seconds"),
        ("Minimum MTTR Successful Recoveries", statistics["timing"]["min_mttr_seconds_successful_recoveries"], "seconds"),
        ("Maximum MTTR Successful Recoveries", statistics["timing"]["max_mttr_seconds_successful_recoveries"], "seconds"),

        ("Average Real MTTD", statistics["timing"]["average_real_mttd_seconds"], "seconds"),
        ("Real MTTD Samples", statistics["timing"]["real_mttd_samples"], "count"),
        ("Average Approx MTTD", statistics["timing"]["average_approx_mttd_seconds"], "seconds"),
        ("Approx MTTD Samples", statistics["timing"]["approx_mttd_samples"], "count"),

        ("Total Unique Pods", unique_pods, "count"),
        ("Total Unique Deployments", unique_deployments, "count"),
    ]

    # ============================================================
    # EXPORT FILES
    # ============================================================
    os.makedirs("reports", exist_ok=True)

    csv_df = pd.DataFrame(metrics_list, columns=["Metric", "Value", "Unit"])
    csv_df.to_csv(OUTPUT_CSV, index=False)
    df.to_csv(OUTPUT_EVENTS_CSV, index=False)

    with open(OUTPUT_JSON, "w", encoding="utf-8") as file:
        json.dump(statistics, file, indent=2)

    print(f"Summary CSV saved to: {OUTPUT_CSV}")
    print(f"Flat events CSV saved to: {OUTPUT_EVENTS_CSV}")
    print(f"JSON report saved to: {OUTPUT_JSON}")

    # ============================================================
    # CONSOLE SUMMARY
    # ============================================================
    print("\n" + "=" * 70)
    print("SELF-HEALING KUBERNETES STATISTICS REPORT — UPDATED")
    print("=" * 70)

    print("\nOverall:")
    print(f"   Total Events Analyzed      : {total_events}")
    print(f"   Time Span                  : {time_span_minutes} minutes")
    print(f"   Events per Minute          : {events_per_minute}")
    print(f"   Unique Experiments         : {unique_experiments}")
    print(f"   Unique Deployments         : {unique_deployments}")
    print(f"   Unique Pods                : {unique_pods}")

    print("\nAnomaly Detection:")
    print(f"   Total Anomalies            : {anomalies_detected}")
    print(f"   Detection Rate             : {anomaly_detection_rate}%")
    print(f"   Affected Deployments       : {affected_deployments}")
    print(f"   Anomaly Distribution       : {anomaly_distribution}")

    print("\nLLM vs Final Decision:")
    print(f"   LLM Decisions              : {llm_decision_distribution}")
    print(f"   Final Decisions            : {final_decision_distribution}")

    print("\nPolicy Layer:")
    print(f"   Policy Overrides           : {policy_overrides}")
    print(f"   Policy Confirmed           : {policy_confirmed}")
    print(f"   Policy Blocks              : {policy_blocks}")
    print(f"   LLM Accepted               : {llm_accepted}")
    print(f"   Override Rate              : {policy_override_rate}%")

    print("\nHealing Actions:")
    print(f"   Remediation Opportunities  : {remediation_opportunities}")
    print(f"   Executed Actions           : {executed_actions}")
    print(f"   Successful Recoveries      : {successful_recoveries}")
    print(f"   Executed Restarts          : {executed_restarts}")
    print(f"   Executed Scale Ups         : {executed_scaleups}")
    print(f"   Cooldown Actions           : {cooldown_actions}")
    print(f"   Max Replicas Reached       : {max_replica_limited_actions}")
    print(f"   Failed Actions             : {failed_actions}")
    print(f"   Action Execution Rate      : {action_execution_rate}%")
    print(f"   Recovery Success Rate      : {recovery_success_rate}%")
    print(f"   Remediation Success Rate   : {remediation_success_rate}%")

    print("\nFalse Positives:")
    print(f"   False Positives            : {false_positives}")
    print(f"   Normal Events              : {normal_events}")
    print(f"   False Positive Rate        : {false_positive_rate}%")

    print("\nTiming:")
    print(f"   Average LLM Latency        : {statistics['timing']['average_llm_latency_seconds']} sec")
    print(f"   Average MTTR               : {statistics['timing']['average_mttr_seconds_successful_recoveries']} sec")
    print(f"   Average Real MTTD          : {statistics['timing']['average_real_mttd_seconds']} sec")
    print(f"   Real MTTD Samples          : {statistics['timing']['real_mttd_samples']}")
    print(f"   Average Approx MTTD        : {statistics['timing']['average_approx_mttd_seconds']} sec")
    print(f"   Approx MTTD Samples        : {statistics['timing']['approx_mttd_samples']}")

    print("\nNotes:")
    print("   - Cooldown is treated as skipped by policy, not as a failed recovery.")
    print("   - MaxReplicasReached is treated as policy-limited, not Kubernetes/API failure.")
    print("   - MTTR average is calculated only from successful recoveries.")
    print("   - Real MTTD uses only logs where mttd_source == 'fault_start_time'.")

    print("\n" + "=" * 70)


if __name__ == "__main__":
    main()
