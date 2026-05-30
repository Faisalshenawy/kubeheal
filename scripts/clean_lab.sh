#!/bin/bash

set -e

NAMESPACE="microservices"
ARCHIVE_DIR="logs/archive"
TS=$(date +%Y%m%d_%H%M%S)

echo "============================================================"
echo "🧹 KubeHeal Clean — Reset lab state before experiments"
echo "Namespace: $NAMESPACE"
echo "Timestamp: $TS"
echo "============================================================"

echo ""
echo "1) Removing Chaos Mesh experiments..."

kubectl delete podchaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete networkchaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete stresschaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete iochaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete timechaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete dnschaos --all -A --ignore-not-found --wait=false --timeout=10s || true
kubectl delete httpchaos --all -A --ignore-not-found --wait=false --timeout=10s || true

echo "✅ Chaos delete requests submitted."

echo "✅ Chaos experiments removed."

echo ""
echo "2) Resetting deployment replicas..."

kubectl scale deployment frontend --replicas=2 -n "$NAMESPACE" || true
kubectl scale deployment currencyservice --replicas=2 -n "$NAMESPACE" || true

kubectl scale deployment adservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment cartservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment checkoutservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment emailservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment paymentservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment productcatalogservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment recommendationservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment shippingservice --replicas=1 -n "$NAMESPACE" || true
kubectl scale deployment redis-cart --replicas=1 -n "$NAMESPACE" || true

echo "✅ Replicas reset."

echo ""
echo "3) Archiving old logs..."

mkdir -p "$ARCHIVE_DIR"

if [ -f logs/healing_log.jsonl ]; then
  mv logs/healing_log.jsonl "$ARCHIVE_DIR/healing_log_old_$TS.jsonl"
fi
touch logs/healing_log.jsonl

if [ -f logs/chaos_events.jsonl ]; then
  mv logs/chaos_events.jsonl "$ARCHIVE_DIR/chaos_log_old_$TS.jsonl"
fi
touch logs/chaos_events.jsonl

echo "✅ Logs archived and reset."

echo ""
echo "4) Waiting for deployments to become available..."

kubectl rollout status deployment/frontend -n "$NAMESPACE" --timeout=120s || true
kubectl rollout status deployment/currencyservice -n "$NAMESPACE" --timeout=120s || true
kubectl rollout status deployment/recommendationservice -n "$NAMESPACE" --timeout=120s || true
kubectl rollout status deployment/cartservice -n "$NAMESPACE" --timeout=120s || true

echo ""
echo "5) Current deployment status:"
kubectl get deploy -n "$NAMESPACE"

echo ""
echo "6) Current pod status:"
kubectl get pods -n "$NAMESPACE"

echo ""
echo "============================================================"
echo "✅ KubeHeal clean completed."
echo "You can now start a fresh experiment."
echo "============================================================"