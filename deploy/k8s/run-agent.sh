#!/usr/bin/env bash
# Run the evidence agent in minikube and open it at http://localhost:8000.
# Runs in the foreground; Ctrl+C removes the agent and stops minikube, which frees its memory.
#
#   deploy/k8s/run-agent.sh             # start (builds the image only if minikube lacks it)
#   deploy/k8s/run-agent.sh --rebuild   # rebuild the image first, after changing the code
#
# The classifier tables come from ../clinvar-pathogenicity-classifier/data/processed;
# set CLASSIFIER_DATA to use another folder with the same two file names.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="${CLASSIFIER_DATA:-$REPO/../clinvar-pathogenicity-classifier/data/processed}"
REBUILD="${1:-}"
PORT=8000
log() { echo "$(date '+%F %T') $*"; }
kubectl() { minikube kubectl -- "$@"; }

for f in clinvar_uniprot_joined.parquet vus_inference_predictions.parquet; do
  [[ -f "$DATA/$f" ]] || { log "missing $DATA/$f"; exit 1; }
done
docker info >/dev/null 2>&1 || { log "Docker is not running: start Docker Desktop"; exit 1; }

MOUNT_PID=""
FORWARD_PID=""
cleanup() {
  [[ -n "$FORWARD_PID" ]] && kill "$FORWARD_PID" 2>/dev/null || true
  log "removing the agent"
  kubectl delete -f "$REPO/deploy/k8s/evidence-agent.yaml" --ignore-not-found >/dev/null || true
  [[ -n "$MOUNT_PID" ]] && kill "$MOUNT_PID" 2>/dev/null || true
  log "stopping minikube"
  minikube stop
}
trap cleanup EXIT

log "starting minikube"
minikube start --driver=docker --memory=2048 --cpus=2

# Make the tables visible inside the node at /mnt/classifier-data (read by the pod's hostPath).
minikube mount "$(cd "$DATA" && pwd):/mnt/classifier-data" >/dev/null 2>&1 &
MOUNT_PID=$!
sleep 5

if [[ "$REBUILD" == "--rebuild" ]] || ! minikube image ls | grep -q "genomic-evidence-agent:latest"; then
  log "building the image inside minikube"
  minikube image build -t genomic-evidence-agent:latest "$REPO"
fi

# Rebuilt from .env each time, so a changed key is picked up.
kubectl create secret generic evidence-agent-env --from-env-file="$REPO/.env" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -f "$REPO/deploy/k8s/evidence-agent.yaml"
# A new pod reads the current secret and image; "apply" alone keeps an unchanged pod.
kubectl rollout restart deployment/evidence-agent >/dev/null

log "waiting for the pod to pass its readiness check"
if ! kubectl rollout status deployment/evidence-agent --timeout=180s; then
  kubectl describe pod -l app=evidence-agent | tail -20
  kubectl logs -l app=evidence-agent --tail=50 || true
  exit 1
fi

# The Service is only reachable inside the cluster; forward a laptop port to it.
kubectl port-forward service/evidence-agent "$PORT:80" >/dev/null &
FORWARD_PID=$!
sleep 2
log "agent running at http://localhost:$PORT (Ctrl+C to stop). Its log follows."
kubectl logs -f deployment/evidence-agent
