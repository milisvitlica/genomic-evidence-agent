#!/usr/bin/env bash
# Run the weekly PubMed job once in minikube, then stop minikube to free its memory.
#
# Safe to call daily or at every login: when fewer than 7 days have passed since the
# last covered day, it exits before starting Docker or minikube.
#
#   deploy/k8s/run-weekly.sh            # run if due
#   deploy/k8s/run-weekly.sh --force    # run now, rebuilding the image first
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
REPORTS="$REPO/outputs/pubmed"
PY="$REPO/venv/bin/python"
FORCE="${1:-}"
mkdir -p "$REPORTS"
log() { echo "$(date '+%F %T') $*"; }

# kubectl matching minikube's Kubernetes version.
kubectl() { minikube kubectl -- "$@"; }

if [[ "$FORCE" != "--force" ]]; then
  if ! REPORTS_DIR="$REPORTS" PYTHONPATH="$REPO/src" "$PY" -m genomic_evidence_agent.jobs.weekly_pubmed --due; then
    log "not due; nothing started"
    exit 0
  fi
fi

# Docker Desktop can still be starting right after login.
for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 5; done
docker info >/dev/null 2>&1 || { log "Docker is not running"; exit 1; }

# If minikube is already up (for example, run-agent.sh is serving the agent), use it and
# leave it running afterwards; stopping it would take the agent down too.
WAS_RUNNING=""
minikube status --format '{{.Host}}' 2>/dev/null | grep -q Running && WAS_RUNNING=1

log "starting minikube"
minikube start --driver=docker --memory=2048 --cpus=2
MOUNT_PID=""
cleanup() {
  [[ -n "$MOUNT_PID" ]] && kill "$MOUNT_PID" 2>/dev/null || true
  if [[ -n "$WAS_RUNNING" ]]; then
    log "minikube was already running; leaving it up"
  else
    log "stopping minikube"
    minikube stop
  fi
}
trap cleanup EXIT

# Make outputs/pubmed visible inside the minikube node at /mnt/pubmed-reports.
minikube mount "$REPORTS:/mnt/pubmed-reports" >/dev/null 2>&1 &
MOUNT_PID=$!
sleep 5

if [[ "$FORCE" == "--force" ]] || ! minikube image ls | grep -q "genomic-evidence-agent:latest"; then
  log "building the image inside minikube"
  minikube image build -t genomic-evidence-agent:latest "$REPO"
fi

# The secret is rebuilt from .env on every run, so a changed key is picked up.
kubectl create secret generic weekly-pubmed-env --from-env-file="$REPO/.env" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -f "$REPO/deploy/k8s/weekly-pubmed.yaml"

# "minikube start" returns before the cluster's DNS (CoreDNS) is ready, most of all when it
# restarts a stopped cluster. A pod started before that cannot resolve PubMed or ntfy.
# So try a lookup from a throwaway pod, with the job's own image, until it works.
log "waiting for cluster DNS"
dns_ok=""
for _ in $(seq 1 18); do
  if kubectl run dns-check --rm -i --restart=Never --quiet \
       --image=genomic-evidence-agent:latest --image-pull-policy=Never --command -- \
       python -c "import socket; socket.getaddrinfo('eutils.ncbi.nlm.nih.gov', 443)" \
       >/dev/null 2>&1; then
    dns_ok=1; break
  fi
  kubectl delete pod dns-check --ignore-not-found >/dev/null 2>&1 || true
  sleep 10
done
[[ -n "$dns_ok" ]] || { log "cluster DNS did not come up within 3 minutes"; exit 1; }

JOB="weekly-pubmed-$(date +%Y%m%d-%H%M%S)"
# Build the Job from the CronJob's template. A forced run passes --force to the job too;
# a Job's pod template cannot be changed once it is created, so it is added here.
kubectl create job "$JOB" --from=cronjob/weekly-pubmed --dry-run=client -o json \
  | FORCE="$FORCE" "$PY" -c '
import json, os, sys
job = json.load(sys.stdin)
if os.environ["FORCE"] == "--force":
    job["spec"]["template"]["spec"]["containers"][0]["args"] = ["--force"]
json.dump(job, sys.stdout)' \
  | kubectl create -f -

status="timeout"
for _ in $(seq 1 120); do
  if [[ "$(kubectl get job "$JOB" -o jsonpath='{.status.succeeded}')" == "1" ]]; then status="succeeded"; break; fi
  if [[ -n "$(kubectl get job "$JOB" -o jsonpath='{.status.failed}')" ]]; then status="failed"; break; fi
  sleep 10
done
kubectl logs "job/$JOB" || true
log "job $JOB $status"
[[ "$status" == "succeeded" ]]
