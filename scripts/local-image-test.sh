#!/usr/bin/env bash
# Build the image and load it straight into kind (no registry needed) for offline demos.
set -euo pipefail
docker build -t library-management:local ./app
kind load docker-image library-management:local --name gitops-demo
echo "Now set image name/newTag in k8s/overlays/dev/kustomization.yaml to library-management / local and push to Git."
