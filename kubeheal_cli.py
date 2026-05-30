#!/usr/bin/env python3
import yaml
import argparse
import subprocess
import sys
from pathlib import Path



PROJECT_DIR = Path(__file__).resolve().parent
ENGINE_FILE = PROJECT_DIR / "kubeheal" / "engine.py"
REPORT_FILE = PROJECT_DIR / "kubeheal" / "report.py"
CHAOS_FILE = PROJECT_DIR / "scripts" / "chaos_boutique.sh"
LAB_FILE = PROJECT_DIR / "scripts" / "start_lab.sh"

#EXPECTED_CONTEXT = "kind-project2026"
CONFIG_FILE = PROJECT_DIR / "configs" / "config.yaml"


def load_config():
    with open(CONFIG_FILE, "r") as f:
        return yaml.safe_load(f)


CONFIG = load_config()
EXPECTED_CONTEXT = CONFIG["kubernetes"]["expected_context"]

def ensure_kube_context():
    """Make sure kubectl is using the correct Kind cluster."""
    try:
        current = subprocess.check_output(
            ["kubectl", "config", "current-context"],
            text=True
        ).strip()

        if current != EXPECTED_CONTEXT:
            print(f"⚠️ Current Kubernetes context is: {current}")
            print(f"🔄 Switching to expected context: {EXPECTED_CONTEXT}")

            subprocess.run(
                ["kubectl", "config", "use-context", EXPECTED_CONTEXT],
                check=True
            )

        print(f"✅ Using Kubernetes context: {EXPECTED_CONTEXT}")

    except subprocess.CalledProcessError:
        print("❌ Failed to verify or switch Kubernetes context.")
        print("Available contexts:")
        subprocess.run(["kubectl", "config", "get-contexts"])
        sys.exit(1)
def run_status():
    """Show current KubeHeal configuration and Kubernetes context."""

    print("\n" + "=" * 70)
    print("KubeHeal Status")
    print("=" * 70)

    # Kubernetes context
    try:
        current_context = subprocess.check_output(
            ["kubectl", "config", "current-context"],
            text=True
        ).strip()
    except subprocess.CalledProcessError:
        current_context = "UNKNOWN"

    expected_context = CONFIG["kubernetes"]["expected_context"]

    context_status = "OK" if current_context == expected_context else "WRONG"

    print("\nKubernetes:")
    print(f"  Current Context : {current_context}")
    print(f"  Expected Context: {expected_context}")
    print(f"  Context Status  : {context_status}")
    print(f"  Namespace       : {CONFIG['kubernetes']['namespace']}")

    # Prometheus
    print("\nPrometheus:")
    print(f"  URL             : {CONFIG['prometheus']['url']}")

    # LLM
    print("\nLLM:")
    print(f"  Provider        : Ollama")
    print(f"  Model           : {CONFIG['ollama']['model']}")
    print(f"  API URL         : {CONFIG['ollama']['url']}")
    print(f"  Timeout         : {CONFIG['ollama']['timeout_seconds']} sec")

    # Thresholds
    print("\nThresholds:")
    print(f"  CPU             : {CONFIG['thresholds']['cpu'] * 100}%")
    print(f"  Memory          : {CONFIG['thresholds']['memory'] * 100}%")
    print(f"  Error Rate      : {CONFIG['thresholds']['error_rate']}%")
    print(f"  Restart Delta   : {CONFIG['thresholds']['restart_delta']}")

    # Engine
    print("\nEngine:")
    print(f"  Scan Interval   : {CONFIG['engine']['scan_interval']} sec")
    print(f"  Cooldown        : {CONFIG['engine']['cooldown_seconds']} sec")
    print(f"  LLM Debounce    : {CONFIG['engine']['llm_debounce_seconds']} sec")
    print(f"  Max Replicas    : {CONFIG['engine']['max_replicas']}")

    # Policy
    print("\nPolicy:")
    print(f"  Rollback Enabled: {CONFIG['policy']['enable_rollback']}")
    print(f"  Min Confidence  : {CONFIG['policy']['min_llm_confidence']}")
    print(f"  Allowed Actions : {', '.join(CONFIG['policy']['allowed_actions'])}")

    # Paths
    print("\nPaths:")
    print(f"  Healing Log     : {CONFIG['paths']['healing_log']}")
    print(f"  Chaos Log       : {CONFIG['paths']['chaos_log']}")
    print(f"  Locust File     : {CONFIG['paths']['locust_file']}")
    print(f"  Reports Dir     : {CONFIG['paths']['reports_dir']}")

    print("\nFiles:")
    print(f"  Engine File     : {'FOUND' if ENGINE_FILE.exists() else 'MISSING'}")
    print(f"  Report File     : {'FOUND' if REPORT_FILE.exists() else 'MISSING'}")
    print(f"  Chaos Script    : {'FOUND' if CHAOS_FILE.exists() else 'MISSING'}")
    print(f"  Lab Script      : {'FOUND' if LAB_FILE.exists() else 'MISSING'}")

    print("\n" + "=" * 70)

def run_watch():
    """Run the self-healing engine."""
    ensure_kube_context()

    if not ENGINE_FILE.exists():
        print(f"ERROR: Engine file not found: {ENGINE_FILE}")
        return

    subprocess.run([sys.executable, str(ENGINE_FILE)])

def run_report():
    """Generate statistics report."""
    if not REPORT_FILE.exists():
        print(f"ERROR: Report file not found: {REPORT_FILE}")
        print("You can add report.py later.")
        return

    subprocess.run([sys.executable, str(REPORT_FILE)])


def run_chaos(scenario):
    """Run a Chaos Mesh scenario."""
    ensure_kube_context()

    valid = ["memory", "cpu", "delay", "loss", "loop", "cleanup"]

    if scenario not in valid:
        print(f"ERROR: Invalid chaos scenario: {scenario}")
        print(f"Valid scenarios: {', '.join(valid)}")
        return

    if not CHAOS_FILE.exists():
        print(f"ERROR: Chaos script not found: {CHAOS_FILE}")
        print("Copy chaos_boutique.sh into scripts/chaos_boutique.sh first.")
        return

    subprocess.run(["bash", str(CHAOS_FILE), scenario])
def run_lab():
    """Start the full lab: port-forward, Locust, dashboards, and engine."""
    ensure_kube_context()

    if not LAB_FILE.exists():
        print(f"ERROR: Lab launcher script not found: {LAB_FILE}")
        print("Create it first at scripts/start_lab.sh")
        return

    subprocess.run(["bash", str(LAB_FILE)])
def run_clean():
    """Clean lab state before experiments."""
    ensure_kube_context()

    clean_file = PROJECT_DIR / "scripts" / "clean_lab.sh"

    if not clean_file.exists():
        print(f"ERROR: Clean script not found: {clean_file}")
        return

    subprocess.run(["bash", str(clean_file)], check=True)

def main():
    parser = argparse.ArgumentParser(
        description="KubeHeal: LLM-assisted self-healing Kubernetes tool"
    )

    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "watch",
        help="Run the continuous self-healing engine"
    )
    subparsers.add_parser(
    "status",
    help="Show KubeHeal configuration and environment status"
)
    subparsers.add_parser(
    "lab",
    help="Start full lab: port-forward, Locust, dashboards, and engine"
)
    subparsers.add_parser(
        "clean",
        help="Clean lab state: remove chaos, reset logs, and reset replicas"
    )

    subparsers.add_parser(
        "report",
        help="Generate statistics report from healing logs"
    )

    chaos_parser = subparsers.add_parser(
        "chaos",
        help="Run a Chaos Mesh scenario"
    )
    chaos_parser.add_argument(
        "scenario",
        help="memory | cpu | delay | loss | loop | cleanup"
    )

    args = parser.parse_args()
    

    if args.command == "watch":
        run_watch()
    elif args.command == "status":
        run_status()
    elif args.command == "report":
        run_report()
    elif args.command == "chaos":
        run_chaos(args.scenario)
    elif args.command == "lab":
        run_lab()
    elif args.command == "clean":
        run_clean()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
