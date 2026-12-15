# GitOps Deployment of a Library Management System (ArgoCD + Kubernetes)

Git is the **single source of truth**. A commit to `app/` triggers CI, which builds an image
and updates the image tag in Git. ArgoCD sees the Git change and syncs the cluster automatically
(with drift detection and self-healing).

```
Developer -> git push -> GitHub Actions (test, build, push image, bump tag in k8s/overlays/dev)
                                   |
                                   v
                     Git repo (manifests = desired state)
                                   |
                         ArgoCD watches & syncs
                                   v
                    Kubernetes: library-dev (auto)  /  library-prod (manual approval)
```

## Project layout
| Path | Purpose |
|---|---|
| `app/` | Flask + SQLite Library app (UI + REST API), Dockerfile, tests |
| `k8s/base/` | Deployment, Service, PVC, ConfigMap (Kustomize base) |
| `k8s/overlays/dev|prod` | Per-environment config, namespace, image tag |
| `argocd/` | ArgoCD `Application` resources (dev = auto-sync, prod = manual sync) |
| `.github/workflows/ci.yml` | CI: tests -> image build -> GitOps tag update |
| `scripts/` | Local cluster + ArgoCD setup helpers |

## Option 1: Run locally in 1 minute (no Kubernetes)
```bash
# plain Python
cd app && pip install -r requirements.txt && python app.py      # http://localhost:5000
# or Docker
docker compose up --build                                       # http://localhost:5000
```
Run tests: `cd app && pytest -q`

## Option 2: Full GitOps demo (kind + ArgoCD)
Prereqs: Docker, [kind](https://kind.sigs.k8s.io), kubectl, a GitHub account.

1. Create a GitHub repo `gitops-library-management` and push this project to it.
2. Replace `YOUR_GITHUB_USERNAME` in these files with your username:
   `k8s/base/deployment.yaml`, `k8s/overlays/*/kustomization.yaml`, `argocd/*.yaml`
   (Linux/mac: `grep -rl YOUR_GITHUB_USERNAME . | xargs sed -i 's/YOUR_GITHUB_USERNAME/<you>/g'`)
3. On GitHub: Settings -> Actions -> General -> Workflow permissions -> **Read and write**.
   After the first CI run, make the package public (Packages -> library-management -> Visibility)
   so the cluster can pull it without credentials.
4. Run `./scripts/setup-local.sh` (creates the cluster, installs ArgoCD, registers the dev app).
5. Port-forward and open:
   ```bash
   kubectl -n argocd port-forward svc/argocd-server 8080:443        # ArgoCD UI, user: admin
   kubectl -n library-dev port-forward svc/library 5000:80          # the app
   ```
6. Register prod too (optional): `kubectl apply -f argocd/application-prod.yaml`, then click **Sync** in the UI.

*No registry? Use `scripts/local-image-test.sh` to load a locally built image into kind.*

## GitOps demo script (for your presentation)
1. **Deploy by commit:** change a title in `app/templates/index.html`, push. CI runs, the tag in `k8s/overlays/dev/kustomization.yaml` changes, ArgoCD syncs, the page updates.
2. **Drift detection / self-heal:** `kubectl -n library-dev scale deploy/library --replicas=3` -> ArgoCD reverts it to 1.
3. **Rollback via Git:** `git revert <commit>` and push -> the cluster returns to the previous version.
4. **Prod approval gate:** dev updates automatically, prod only on manual Sync.

## API quick reference
`GET /api/books`, `POST /api/books`, `GET/POST /api/members`, `POST /api/issue`, `POST /api/return/<loan_id>`, `GET /healthz`, `GET /readyz`, `GET /api/info`

Note: SQLite on one PVC means a single replica. For multi-replica scaling, swap in PostgreSQL.
