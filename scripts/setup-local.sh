#!/usr/bin/env bash
# Creates a local kind cluster, installs ArgoCD and registers the dev app.
# Prereqs: docker, kind, kubectl
set -euo pipefail

kind create cluster --name gitops-demo || true
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
echo "Waiting for ArgoCD server..."
kubectl -n argocd rollout status deploy/argocd-server --timeout=300s

kubectl apply -f argocd/application-dev.yaml

echo
echo "ArgoCD admin password:"
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo
echo
echo "Open ArgoCD UI : kubectl -n argocd port-forward svc/argocd-server 8080:443   -> https://localhost:8080 (user: admin)"
echo "Open the app   : kubectl -n library-dev port-forward svc/library 5000:80     -> http://localhost:5000"
