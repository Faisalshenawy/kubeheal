#!/bin/bash
# =============================================================================
#  chaos_boutique.sh — Chaos Mesh Fault Injection for Google Online Boutique
#  Master's Thesis  : Self-Healing Kubernetes Using LLM
#  Author           : Faisal
#
#  PURPOSE: Every scenario logs a JSON marker to chaos_events.jsonl
#           so you can line it up exactly with healing_log.jsonl
#
#  CORRELATION: match "chaos_id" in chaos_events.jsonl
#               with "detected_anomaly" + "timestamp" in healing_log.jsonl
#
#  Usage:
#    bash chaos_boutique.sh          ← interactive menu (recommended)
#    bash chaos_boutique.sh loop     ← run all 4 in infinite loop
#    bash chaos_boutique.sh memory   ← single scenario
#    bash chaos_boutique.sh cpu
#    bash chaos_boutique.sh delay
#    bash chaos_boutique.sh loss
#    bash chaos_boutique.sh cleanup
# =============================================================================

set -euo pipefail

# ================================================================
# CONFIGURATION
# ================================================================
NAMESPACE="microservices"
CHAOS_NAMESPACE="chaos-mesh"
CHAOS_LOG="logs/chaos_events.jsonl"          # ← correlate with healing_log.jsonl

# Durations — how long each fault runs (seconds)hube
DUR_MEMORY=180    # 3 minutes
DUR_CPU=300     # 5 minutes
DUR_DELAY=90      # 1.5 minutes
DUR_LOSS=120      # 2 minutes

# Wait after each fault before moving to next (give engine time to respond)
WAIT_AFTER=30     # 30 seconds gap between scenarios

# ================================================================
# COLORS
# ================================================================
RED='\033[0;31m'; GRN='\033[0;32m'; YLW='\033[1;33m'
BLU='\033[0;34m'; CYN='\033[0;36m'; WHT='\033[1;37m'; RST='\033[0m'

# ================================================================
# CORE HELPERS
# ================================================================
now_iso()  { date '+%Y-%m-%dT%H:%M:%S'; }
now_epoch(){ date +%s; }

# ---- print a visible separator so terminal is easy to read ----
banner_scenario() {
    local num="$1" name="$2" target="$3"
    echo ""
    echo -e "${YLW}╔══════════════════════════════════════════════════════════╗${RST}"
    echo -e "${YLW}║  SCENARIO $num : $name${RST}"
    echo -e "${YLW}║  Target    : $target${RST}"
    echo -e "${YLW}║  Time      : $(now_iso)${RST}"
    echo -e "${YLW}╚══════════════════════════════════════════════════════════╝${RST}"
}

# ---- write a JSON marker to chaos_events.jsonl ----
log_chaos() {
    local phase="$1"      # START or END
    local chaos_id="$2"
    local scenario="$3"
    local target_svc="$4"
    local fault_type="$5"
    local params="$6"

    local entry
    entry=$(cat <<JSON
{"phase":"$phase","chaos_id":"$chaos_id","scenario":"$scenario","target_service":"$target_svc","fault_type":"$fault_type","params":$params,"timestamp":"$(now_iso)","epoch":$(now_epoch)}
JSON
)
    echo "$entry" >> "$CHAOS_LOG"
    echo -e "${CYN}[CHAOS-LOG]${RST} $entry"
}

# ---- countdown timer so you can see how long is left ----
countdown() {
    local seconds="$1" label="$2"
    echo -e "${BLU}  ⏳ Waiting ${seconds}s — $label${RST}"
    for (( i=seconds; i>0; i-- )); do
        printf "\r     %3ds remaining …" "$i"
        sleep 1
    done
    printf "\r     Done.               \n"
}

# ================================================================
# CLEANUP
# ================================================================
cleanup() {
    echo ""
    echo -e "${RED}🛑 Stopping all chaos experiments …${RST}"
    kubectl delete stresschaos  --all -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    kubectl delete networkchaos --all -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    log_chaos "CLEANUP" "all" "cleanup" "all" "none" '{"action":"deleted all chaos resources"}'
    echo -e "${GRN}✅ Cleanup done.${RST}"
    exit 0
}
trap cleanup SIGINT SIGTERM

# ================================================================
# SCENARIO 1 — MEMORY LEAK (recommendationservice)
# ================================================================
scenario_memory() {
    local CHAOS_ID="MEM-$(now_epoch)"
    local TARGET="recommendationservice"
    local SIZE="320MB"

    banner_scenario "1" "MEMORY LEAK  →  HighMemory / OOMKilled" "$TARGET"

    # Log START marker — healing engine should detect HighMemory
    log_chaos "START" "$CHAOS_ID" "MemoryLeak" "$TARGET" "StressChaos" \
        "{\"size\":\"$SIZE\",\"workers\":1,\"duration\":\"${DUR_MEMORY}s\"}"

    echo -e "${RED}  💉 Injecting ${SIZE} memory stress into $TARGET …${RST}"

    kubectl apply -f - <<EOF
apiVersion: chaos-mesh.org/v1alpha1
kind: StressChaos
metadata:
  name: ${CHAOS_ID,,}
  namespace: $CHAOS_NAMESPACE
  labels:
    chaos-id: "$CHAOS_ID"
    scenario: "memory-leak"
    thesis-run: "true"
spec:
  mode: one
  selector:
    namespaces: ["$NAMESPACE"]
    labelSelectors:
      app: $TARGET
  stressors:
    memory:
      workers: 1
      size: "$SIZE"
  duration: "${DUR_MEMORY}s"
EOF

    echo -e "${GRN}  ✅ StressChaos applied — chaos_id: $CHAOS_ID${RST}"
    echo -e "${WHT}  📌 Match this in healing_log.jsonl:${RST}"
    echo -e "     detected_anomaly = HighMemory  OR  OOMKilled"
    echo -e "     deployment       = $TARGET"
    echo -e "     timestamp        ≈ $(now_iso) + up to 60s"

    countdown $DUR_MEMORY "memory stress running — watch healing_log.jsonl"

    log_chaos "END" "$CHAOS_ID" "MemoryLeak" "$TARGET" "StressChaos" \
        "{\"size\":\"$SIZE\",\"duration_actual\":\"${DUR_MEMORY}s\"}"

    kubectl delete stresschaos "${CHAOS_ID,,}" -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    echo -e "${GRN}  🧹 Chaos resource removed.${RST}"
    countdown $WAIT_AFTER "cooldown before next scenario"
}

# ================================================================
# SCENARIO 2 — CPU STRESS (productcatalogservice)
# ================================================================
scenario_cpu() {
    local CHAOS_ID="CPU-$(now_epoch)"
    local TARGET="productcatalogservice"
    local WORKERS=100
    local LOAD=100

    banner_scenario "2" "CPU STRESS  →  HighCPU / SCALE_UP" "$TARGET"

    log_chaos "START" "$CHAOS_ID" "CpuStress" "$TARGET" "StressChaos" \
        "{\"workers\":$WORKERS,\"load\":$LOAD,\"duration\":\"${DUR_CPU}s\"}"

    echo -e "${RED}  💉 Injecting ${LOAD}% CPU stress (${WORKERS} workers) into $TARGET …${RST}"

    kubectl apply -f - <<EOF
apiVersion: chaos-mesh.org/v1alpha1
kind: StressChaos
metadata:
  name: ${CHAOS_ID,,}
  namespace: $CHAOS_NAMESPACE
  labels:
    chaos-id: "$CHAOS_ID"
    scenario: "cpu-stress"
    thesis-run: "true"
spec:
  mode: one
  selector:
    namespaces: ["$NAMESPACE"]
    labelSelectors:
      app: $TARGET
  stressors:
    cpu:
      workers: $WORKERS
      load: $LOAD
  duration: "${DUR_CPU}s"
EOF

    echo -e "${GRN}  ✅ StressChaos applied — chaos_id: $CHAOS_ID${RST}"
    echo -e "${WHT}  📌 Match this in healing_log.jsonl:${RST}"
    echo -e "     detected_anomaly = HighCPU"
    echo -e "     deployment       = $TARGET"
    echo -e "     llm.decision     = SCALE_UP  (expected)"
    echo -e "     timestamp        ≈ $(now_iso) + up to 60s"

    countdown $DUR_CPU "CPU stress running — watch healing_log.jsonl"

    log_chaos "END" "$CHAOS_ID" "CpuStress" "$TARGET" "StressChaos" \
        "{\"workers\":$WORKERS,\"load\":$LOAD,\"duration_actual\":\"${DUR_CPU}s\"}"

    kubectl delete stresschaos "${CHAOS_ID,,}" -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    echo -e "${GRN}  🧹 Chaos resource removed.${RST}"
    countdown $WAIT_AFTER "cooldown before next scenario"
}

# ================================================================
# SCENARIO 3 — NETWORK DELAY (cartservice)
# ================================================================
scenario_delay() {
    local CHAOS_ID="NET-$(now_epoch)"
    local TARGET="cartservice"
    local LATENCY="1000ms"
    

    banner_scenario "3" "NETWORK DELAY  →  NetworkError / RESTART" "$TARGET"

    log_chaos "START" "$CHAOS_ID" "NetworkDelay" "$TARGET" "NetworkChaos" \
        "{\"latency\":\"$LATENCY\",\"duration\":\"${DUR_DELAY}s\"}"

    echo -e "${RED}  💉 Injecting ${LATENCY} network delay into $TARGET …${RST}"

    kubectl apply -f - <<EOF
apiVersion: chaos-mesh.org/v1alpha1
kind: NetworkChaos
metadata:
  name: ${CHAOS_ID,,}
  namespace: $CHAOS_NAMESPACE
  labels:
    chaos-id: "$CHAOS_ID"
    scenario: "network-delay"
    thesis-run: "true"
spec:
  action: delay
  mode: one
  selector:
    namespaces: ["$NAMESPACE"]
    labelSelectors:
      app: $TARGET
  delay:
    latency: "$LATENCY"
  duration: "${DUR_DELAY}s"
EOF

    echo -e "${GRN}  ✅ NetworkChaos applied — chaos_id: $CHAOS_ID${RST}"
    echo -e "${WHT}  📌 Match this in healing_log.jsonl:${RST}"
    echo -e "     fault_type       = network_delay"
    echo -e "     target_service   = $TARGET"
    echo -e "     detected_anomaly = HighErrorRate OR HighCPU OR HighLatency-like symptom"
    echo -e "     deployment       = $TARGET OR frontend"
    echo -e "     timestamp        ≈ $(now_iso) + up to 60s"

    countdown $DUR_DELAY "network delay running — watch healing_log.jsonl"

    log_chaos "END" "$CHAOS_ID" "NetworkDelay" "$TARGET" "NetworkChaos" \
        "{\"latency\":\"$LATENCY\",\"duration_actual\":\"${DUR_DELAY}s\"}"

    kubectl delete networkchaos "${CHAOS_ID,,}" -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    echo -e "${GRN}  🧹 Chaos resource removed.${RST}"
    countdown $WAIT_AFTER "cooldown before next scenario"
}
# ================================================================
# SCENARIO 4 — PACKET LOSS (cartservice)
# ================================================================
scenario_loss() {
    local CHAOS_ID="PKT-$(now_epoch)"
    local TARGET="cartservice"
    local LOSS_PCT="90"

    banner_scenario "4" "PACKET LOSS  →  HighErrorRate / RESTART" "$TARGET"

    log_chaos "START" "$CHAOS_ID" "PacketLoss" "$TARGET" "NetworkChaos" \
        "{\"loss_percent\":$LOSS_PCT,\"duration\":\"${DUR_LOSS}s\"}"

    echo -e "${RED}  💉 Injecting ${LOSS_PCT}% packet loss into $TARGET …${RST}"

    kubectl apply -f - <<EOF
apiVersion: chaos-mesh.org/v1alpha1
kind: NetworkChaos
metadata:
  name: ${CHAOS_ID,,}
  namespace: $CHAOS_NAMESPACE
  labels:
    chaos-id: "$CHAOS_ID"
    scenario: "packet-loss"
    thesis-run: "true"
spec:
  action: loss
  mode: one
  selector:
    namespaces: ["$NAMESPACE"]
    labelSelectors:
      app: $TARGET
  loss:
    loss: "$LOSS_PCT"
  duration: "${DUR_LOSS}s"
EOF

    echo -e "${GRN}  ✅ NetworkChaos applied — chaos_id: $CHAOS_ID${RST}"
    echo -e "${WHT}  📌 Match this in healing_log.jsonl:${RST}"
    echo -e "     detected_anomaly = HighErrorRate"
    echo -e "     deployment       = $TARGET"
    echo -e "     metrics.rps      drops significantly"
    echo -e "     metrics.error_rate > 5%  (expected)"
    echo -e "     timestamp        ≈ $(now_iso) + up to 60s"

    countdown $DUR_LOSS "packet loss running — watch healing_log.jsonl"

    log_chaos "END" "$CHAOS_ID" "PacketLoss" "$TARGET" "NetworkChaos" \
        "{\"loss_percent\":$LOSS_PCT,\"duration_actual\":\"${DUR_LOSS}s\"}"

    kubectl delete networkchaos "${CHAOS_ID,,}" -n "$CHAOS_NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    echo -e "${GRN}  🧹 Chaos resource removed.${RST}"
    countdown $WAIT_AFTER "cooldown after last scenario"
}

# ================================================================
# CONTINUOUS LOOP
# ================================================================
run_loop() {
    local cycle=0
    echo -e "${GRN}🚀 Starting continuous chaos loop. Press Ctrl+C to stop.${RST}"
    echo -e "${CYN}   Logs → $CHAOS_LOG  |  Match with → healing_log.jsonl${RST}\n"

    while true; do
        cycle=$((cycle + 1))
        echo ""
        echo -e "${WHT}════════════════════════════════════════════════════════════${RST}"
        echo -e "${WHT}  🔁  CHAOS CYCLE #$cycle  |  $(now_iso)${RST}"
        echo -e "${WHT}════════════════════════════════════════════════════════════${RST}"

        log_chaos "CYCLE_START" "CYCLE-$cycle" "FullCycle" "all" "none" \
            "{\"cycle\":$cycle}"

        scenario_memory
        scenario_cpu
        scenario_delay
        scenario_loss

        log_chaos "CYCLE_END" "CYCLE-$cycle" "FullCycle" "all" "none" \
            "{\"cycle\":$cycle}"

        echo -e "${GRN}✅ Cycle #$cycle complete.${RST}"
        echo -e "${CYN}   Check: tail -f healing_log.jsonl${RST}"
    done
}

# ================================================================
# INTERACTIVE MENU
# ================================================================
menu() {
    echo ""
    echo -e "${WHT}╔══════════════════════════════════════════════════════════╗${RST}"
    echo -e "${WHT}║  💥  Chaos Injection — Google Online Boutique            ║${RST}"
    echo -e "${WHT}║  Logs  : $CHAOS_LOG                        ║${RST}"
    echo -e "${WHT}║  Match : healing_log.jsonl                               ║${RST}"
    echo -e "${WHT}╚══════════════════════════════════════════════════════════╝${RST}"
    echo ""
    echo "  1)  Memory Leak    → recommendationservice  (HighMemory / OOMKilled)"
    echo "  2)  CPU Stress     → productcatalogservice  (HighCPU / SCALE_UP)"
    echo "  3)  Network Delay  → frontend               (HighErrorRate / RESTART)"
    echo "  4)  Packet Loss    → cartservice            (HighErrorRate / RESTART)"
    echo "  5)  Run ALL in loop (infinite — Ctrl+C to stop)"
    echo "  6)  Cleanup all chaos resources"
    echo ""
    echo -e "  Namespace: ${CYN}$NAMESPACE${RST}  |  Chaos NS: ${CYN}$CHAOS_NAMESPACE${RST}"
    echo ""
    read -rp "  Enter choice [1-6]: " choice

    case "$choice" in
        1) scenario_memory ;;
        2) scenario_cpu    ;;
        3) scenario_delay  ;;
        4) scenario_loss   ;;
        5) run_loop        ;;
        6) cleanup         ;;
        *) echo -e "${RED}Invalid choice${RST}" ;;
    esac
}

# ================================================================
# ENTRYPOINT
# ================================================================
case "${1:-menu}" in
    memory)  scenario_memory ;;
    cpu)     scenario_cpu    ;;
    delay)   scenario_delay  ;;
    loss)    scenario_loss   ;;
    loop)    run_loop        ;;
    cleanup) cleanup         ;;
    menu)    menu            ;;
    *)
        echo "Usage: $0 {memory|cpu|delay|loss|loop|cleanup|menu}"
        exit 1
        ;;
esac