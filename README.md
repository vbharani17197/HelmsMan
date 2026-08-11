# Helmsman — an AI-native DevOps platform

## The problem

Deploying an application is still mostly manual glue work. You clone a repo,
squint at it to figure out the language, framework, and how it's meant to run,
hand-write a Dockerfile, wire up a compose file, add a CI pipeline, set up health
checks, and hope you remembered a rollback path. Do it across a few different
stacks and you're re-solving the same puzzle every time — and every hand-written
pipeline is one more thing to maintain and get subtly wrong.

Most tools that promise to help are really configuration engines: they still
expect *you* to describe the build, the ports, the services. The understanding —
"what is this project and how should it be deployed?" — stays in your head.

**Helmsman closes that gap.** Point it at a repository and it analyzes the code,
infers how the app should be deployed, generates the entire pipeline
(Dockerfile, Compose, CI, Terraform, Kubernetes manifests, health checks,
rollback scripts), deploys it after your approval, watches its health, and rolls
back automatically when something breaks — all driven by plain-English commands
like *"deploy this project"* or *"rollback the last deployment."*

It runs on a single self-hosted box. It needs no external CI/CD service and no
API key to function (the natural-language layer works fully offline).

---

## What it looks like

The control plane is where everything happens — add a repo on the left, and
Helmsman analyzes it on ingest.

![Helmsman control plane](docs/screenshots/01-control-plane-empty.png)

Once a project is added, the **Analysis** panel shows what Helmsman understood
about the code entirely on its own — language, runtime, package manager,
detected databases, exposed ports, and the environment variables the app
expects — with no configuration from you.

![Repository analysis panel](docs/screenshots/02-analysis-panel.png)

Deployments are tracked as a timeline with live status, strategy, and an
assessed risk level. High-risk actions (anything touching a database, or a VPS)
require explicit confirmation before they run.

![Deployment timeline and event log](docs/screenshots/03-deployment-timeline.png)

Running self-hosted on a single instance — the backend, frontend, and Redis come
up together, and the platform serves its own health checks.

![Backend running healthy on a single host](docs/screenshots/04-backend-logs-healthy.png)

---

## What it does

- **Ingests** projects from local folders, ZIP uploads, GitHub, GitLab, and
  Bitbucket.
- **Analyzes** the repo: language, framework, runtime, build system, package
  manager, Docker support, databases, environment variables, exposed ports —
  then infers a deployment strategy. The detection is hand-built, not delegated
  to an existing CI/CD product.
- **Generates** a Dockerfile (if missing), Docker Compose, a GitHub Actions
  pipeline, deploy/rollback scripts, health checks — plus **Terraform** (docker
  provider) and **Kubernetes manifests**.
- **Deploys** via Docker, Compose, or Kubernetes (VPS uses the same Docker
  primitives), gated by a risk assessment that requires explicit confirmation
  for high-risk actions.
- **Monitors and auto-rolls-back** on failed health checks, failed deploys, or
  crashes — preserving full deployment history.
- **Redeploys on push** via signature-verified GitHub/GitLab webhooks.
- **Understands natural language** — "deploy this project", "rollback the last
  deployment", "scale to 3", "generate terraform", "explain why deployment
  failed" — through a LangGraph pipeline with prompt-injection protection.
- **Scales** horizontally on Compose (`--scale`) and Kubernetes
  (`kubectl scale`).

---

## Architecture

```
frontend (React/TS, nginx)  ──►  backend (FastAPI)
                                   ├─ AI Engine (LangGraph, rule-based NLU)
                                   ├─ Security Layer  (validation, trust, risk)
                                   ├─ Repository Analyzer
                                   ├─ Deployment Planner
                                   ├─ Pipeline Generator (Docker/Compose/CI/TF/K8s)
                                   ├─ Orchestrator (Deploy + Rollback + Monitoring)
                                   ├─ Source adapters   (local/zip/github/gitlab/bitbucket)
                                   ├─ Engine adapters   (docker/compose/vps/kubernetes)
                                   ├─ Webhook Engine    (github/gitlab, signed)
                                   ├─ Knowledge Base / Notifications
                                   └─ SQLite + Redis
```

Swappable parts (repo sources, deployment engines) sit behind abstract base
classes with registries, so new VCS hosts or deploy targets plug in without
touching callers.

---

## The AI engine

Natural-language commands run through a **LangGraph** state graph
(`sanitize → parse_intent → plan_workflow`). The graph nodes call a
deterministic rule-based NLU, so it needs **no API key and makes no external
calls** — fully self-hostable. If `langgraph` isn't installed, it degrades to a
linear rule-based pipeline automatically. Every node is a pure,
JSON-in/JSON-out function, so the same steps can be exposed as MCP tools.

---

## Security model

- No secret is hardcoded; everything is read from `.env` at runtime.
- Secrets are masked in logs via a logging filter.
- All user input is validated; repo hosts are checked against an allow-list.
- Natural-language input is run through prompt-injection neutralisation.
- Deployment commands are restricted to an allow-list of binaries and scanned
  for shell metacharacters before execution.
- Deployment risk is assessed; high-risk actions require explicit confirmation.

---

## Run it

Requires Docker + Docker Compose on the host.

```bash
cp .env.example .env          # tokens optional for public repos
docker compose up --build
```

Then open **http://localhost:8080**.

The backend mounts the host Docker socket so it can build and run the
applications it manages (Docker-outside-of-Docker). Run it on a host you trust.

To host it on a single AWS EC2 instance, see
[`DEPLOY_AWS_EC2.md`](./DEPLOY_AWS_EC2.md) — a step-by-step console + CLI guide.

### Quick tour

1. Add a project (left rail) — paste a public GitHub URL. It's analyzed
   immediately.
2. Review the **Analysis** panel and click **deploy** (high-risk deploys need
   explicit confirmation).
3. Watch the **Deployment timeline** and event log.
4. Type a command like `rollback the last deployment` and hit **run**.

A good first repo to try is a simple containerized web service — Helmsman
detects the framework and port, generates the pipeline, and deploys to
`healthy`.

---

## Tech stack

FastAPI · SQLAlchemy · SQLite · Redis · React · TypeScript · Vite · nginx ·
Docker · Docker Compose · LangGraph.

---

## Scope and honest limits

- Best suited to **containerizable web services** — apps that expose an HTTP port
  Helmsman can health-check. Pure batch/agent scripts that run and exit aren't a
  fit for the health-check-and-rollback model yet.
- The **pip** Python path is fully supported; **Poetry**-based projects are on
  the roadmap.
- Kubernetes deploys are implemented against `kubectl`; the generated IaC and
  manifests currently target the local Docker provider, not managed cloud
  services (AWS ECS/EKS/RDS) — that's a planned adapter.

---

*This is a learning-oriented build: the platform's core intelligence — repository
analysis, deployment planning, pipeline generation, the NLU command engine, and
rollback logic — is implemented directly rather than delegated to an existing
CI/CD product.*
