#!/bin/bash

PROJECT_DIR="$HOME/anomaly-detection"
VENV_DIR="$PROJECT_DIR/.venv"

echo "🧹 Cleaning previous lab processes..."

# Safer cleanup: kill port-forward and locust only
pkill -f "kubectl port-forward" 2>/dev/null
pkill -f "locust" 2>/dev/null

sleep 2

cd "$PROJECT_DIR" || exit 1
EXPECTED_CONTEXT="kind-project2026"
CURRENT_CONTEXT=$(kubectl config current-context 2>/dev/null)

if [ "$CURRENT_CONTEXT" != "$EXPECTED_CONTEXT" ]; then
    echo "⚠️ Current Kubernetes context is: $CURRENT_CONTEXT"
    echo "🔄 Switching to expected context: $EXPECTED_CONTEXT"
    kubectl config use-context "$EXPECTED_CONTEXT"

    if [ $? -ne 0 ]; then
        echo "❌ Failed to switch Kubernetes context."
        echo "Available contexts:"
        kubectl config get-contexts
        exit 1
    fi
fi

echo "✅ Using Kubernetes context: $(kubectl config current-context)"

# Activate Python environment
if [ -d "$VENV_DIR" ]; then
    source "$VENV_DIR/bin/activate"
elif [ -d "$PROJECT_DIR/venv" ]; then
    source "$PROJECT_DIR/venv/bin/activate"
else
    echo "❌ Python virtual environment not found."
    echo "Create it using: python3 -m venv .venv"
    exit 1
fi

# Function to open the port in the background
# start_forward() {
#     SERVICE=$1
#     NAMESPACE=$2
#     LOCAL_PORT=$3
#     REMOTE_PORT=$4

#     kubectl port-forward -n "$NAMESPACE" svc/"$SERVICE" "$LOCAL_PORT":"$REMOTE_PORT" > /dev/null 2>&1 &
#     echo "🔗 Started binding $SERVICE to localhost:$LOCAL_PORT"
# }
start_forward() {
    SERVICE=$1
    NAMESPACE=$2
    LOCAL_PORT=$3
    REMOTE_PORT=$4

    mkdir -p logs

    kubectl port-forward -n "$NAMESPACE" svc/"$SERVICE" "$LOCAL_PORT":"$REMOTE_PORT" \
        > "logs/port-forward-${SERVICE}.log" 2>&1 &

    PF_PID=$!
    sleep 1

    if ps -p "$PF_PID" > /dev/null; then
        echo "🔗 Started binding $SERVICE to localhost:$LOCAL_PORT"
    else
        echo "❌ Failed to bind $SERVICE to localhost:$LOCAL_PORT"
        echo "Check: logs/port-forward-${SERVICE}.log"
    fi
}

echo "🚀 Starting port forwards..."

start_forward "frontend" "microservices" 8080 80
start_forward "kiali" "istio-system" 20001 20001
start_forward "grafana" "istio-system" 3000 3000
start_forward "prometheus" "istio-system" 9090 9090

echo "⏳ Verifying app readiness before running Locust..."

until curl -s --output /dev/null --silent --head --fail http://localhost:8080; do
    printf '.'
    sleep 1
done

echo -e "\n✅ Application is ready now!"

while ! nc -z localhost 8080; do
    echo "⏳ Waiting for frontend tunnel..."
    sleep 1
done

echo "✅ Frontend is UP!"

echo "🐝 Starting Locust..."

if command -v gnome-terminal >/dev/null 2>&1; then
    gnome-terminal -- bash -c "cd $PROJECT_DIR && source $VENV_DIR/bin/activate 2>/dev/null || source venv/bin/activate; locust -f locustfile.py --host http://localhost:8080; exec bash"
else
    echo "⚠️ gnome-terminal not found. Starting Locust in background."
    locust -f locustfile.py --host http://localhost:8080 > logs/locust.log 2>&1 &
fi

echo "------------------------------------------------------"
echo "🌐 App        : http://localhost:8080"
echo "🎨 Kiali      : http://localhost:20001/kiali"
echo "📈 Grafana    : http://localhost:3000"
echo "📊 Prometheus : http://localhost:9090"
echo "🧠 Engine     : Starting kubeheal engine..."
echo "------------------------------------------------------"

mkdir -p logs reports

python3 kubeheal/engine.py