<div align="center">

# OpsPilot

**Agentic incident response — alert in, gated remediation out.**

[![CI](https://github.com/ARYANRAJ1121/OpsPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/ARYANRAJ1121/OpsPilot/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11+-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-6B46C1?style=flat)](https://github.com/langchain-ai/langgraph)
[![Version](https://img.shields.io/badge/version-1.3.0-0ea5e9?style=flat)](./CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-22C55E?style=flat)](./LICENSE)

Ingest from Slack · Investigate with specialised agents · Execute only after deterministic safety gates

</div>

---

## Why OpsPilot

Most “AI ops” demos let a model decide what to run in production. OpsPilot does the opposite:

| Layer | Role |
|-------|------|
| **LLM (optional Groq)** | Narrative enrichment + tool/action *suggestions* |
| **Pure Python gates** | Provenance, policy tiers, confidence routing — **what may execute** |
| **HITL** | Interrupt / resume via Slack buttons, web UI, or CLI |
| **$0 by default** | Simulated / dry-run remediations; no cloud bill required |

**Live path proven:** Slack Socket Mode → triage → auto-execute, HITL buttons, high-risk pause, or escalate — replies change with the alert.

---

## How it works

```mermaid
flowchart TD
  sources["Slack / Jira / GitHub / Tickets / Logs"] --> ingestServer["Unified FastAPI"]
  ingestServer --> lgPipeline["LangGraph pipeline"]
  lgPipeline --> ingest["Ingestion"]
  ingest --> severityRouter["Router"]
  severityRouter --> invest["Investigation"]
  severityRouter --> knowledge["Knowledge"]
  severityRouter --> customer["Customer Comm"]
  invest --> diagnosis["Evidence + Diagnosis"]
  knowledge --> diagnosis
  diagnosis --> planner["Action Planner"]
  planner --> provenance["Provenance Gate"]
  provenance --> policy["Policy Engine"]
  policy --> confidence["Confidence Router"]
  confidence -->|"safe + high conf"| execNode["Execution"]
  confidence -->|risky| hitl["Human Approval"]
  hitl -->|approved| execNode
  hitl -->|rejected| escalate["Escalate"]
  execNode --> tools["Simulated / dry-run tools"]
  lgPipeline --> traces["JSONL traces"]
  hitl --> queue["Durable approval queue"]
  queue --> slackUI["Slack buttons"]
  queue --> webUI["/approvals"]
```

### Safety gates (no LLM)

1. **Provenance** — every action must cite real `tool_output_id`s from this incident (never raw alert text).
2. **Policy** — tools classified Tier 1 / 2 / 3; high-risk writes always need a human.
3. **Confidence** — score vs `OPSPILOT_CONFIDENCE_THRESHOLD` → auto-execute, HITL, or escalate.

---

## Features

- **8 agents** — ingestion, router, investigation, knowledge, customer comms, diagnosis, planner, execution  
- **Ingest** — Slack Socket Mode (no public URL) or Events API, plus Jira, GitHub, tickets, logs  
- **Slack outcomes** — same bot, different cards: auto-execute, HITL Approve/Reject, high-risk pause, escalate, cache flush  
- **Groq** — free-tier enrichment + optional LLM planning (heuristic fallback always available)  
- **Guardrails** — deterministic checks (+ optional Groq judge)  
- **Durable HITL** — SQLite LangGraph checkpoints + JSON approval queue (survives restart)  
- **Approvals UI** — `/approvals` and `/api/approvals` (token-protectable)  
- **CLI** — `run`, `eval`, `eval-gates`, `eval-retrieval`, `serve`, `doctor`, `smoke-slack`, `smoke-webhooks`
- **Observability** — JSONL traces + optional Langfuse (`pip install 'opspilot[observability]'`)  
- **Tool contracts** — Pydantic validation on every tool call  
- **Cloud deploy** — Docker image for GCP Cloud Run / AWS App Runner (`docs/DEPLOY_CLOUD.md`)  
- **Offline-first** — full pipeline without any API keys  

---

## Retrieval and evaluation

The knowledge agent uses local hybrid RAG, replacing the former simulated runbook lookup.
It indexes `data/runbooks`, `data/postmortems`, incident history, and deployment history;
rewrites informal alerts into SRE-oriented searches; fuses BM25 and semantic vector results;
then reranks top evidence. Document and chunk IDs flow into the evidence graph, hypotheses,
provenance gate, and JSONL traces.

```bash
# Optional local sentence-transformer and Qdrant dependencies
pip install -e ".[dev,rag]"

# Score Recall@K, Precision@K, MRR, and NDCG against 15 labelled cases
# (CI runs this with --min-recall 0.9 --min-mrr 0.8 and fails on regression)
opspilot eval-retrieval

# Recreate the checked-in 100-case incident benchmark
python scripts/generate_benchmark.py
```

The default local fallback remains deterministic and dependency-free. If a cached
`sentence-transformers` model is present it is used automatically; retrieval failure never
prevents the deterministic safety gates from running.

---

## Quickstart

```bash
git clone https://github.com/ARYANRAJ1121/OpsPilot.git
cd OpsPilot
pip install -e ".[dev]"
cp .env.example .env          # optional — works offline with empty keys
```

After install, **one command** to talk to Slack (Socket Mode — no Cloudflare URL):

```bash
# .env: SLACK_BOT_TOKEN, SLACK_SIGNING_SECRET, SLACK_APP_TOKEN=xapp-…
# Slack app: Socket Mode ON + Event Subscriptions (message.channels, app_mention)
opspilot serve          # Windows: .\start.ps1
```

CLI-only (no Slack) is still:

```bash
opspilot run "ALERT: api-service error rate 18% — p99 latency 4200ms"
```

Force the human-approval path:

```bash
# Windows PowerShell
$env:OPSPILOT_CONFIDENCE_THRESHOLD="0.99"
opspilot run --approve "ALERT: api-service error rate 18%"
```

### Live Slack ($0)

Enable **Socket Mode** + `SLACK_APP_TOKEN`, then `opspilot serve`. **Different Slack posts hit different outcomes** (replies and gates change):

```text
incident: api-service error rate 18%
incident: need approval — api-service error rate 18%
incident: delete production api-service
incident: escalate — unknown blast radius on api-service
incident: flush cache on api-service
```

Auto-execute · HITL buttons · high-risk HITL · escalate · reversible cache flush. Keep `.\start.ps1` running.

Full walkthrough: **[docs/FREE_SLACK_GROQ.md](./docs/FREE_SLACK_GROQ.md)**

---

## Run in production (Docker)

One container, secrets from `.env`, durable state on a named volume.

```bash
docker compose up -d --build      # build and start
docker compose ps                 # STATUS shows (healthy) once /healthz passes
docker compose logs -f opspilot   # look for slack.socket_mode_ready
```

What the deployment does:

- **Durable HITL:** LangGraph checkpoints, the approval queue and traces live on the `opspilot-data` volume, so a pending approval survives a restart or crash and can still be approved afterwards.
- **Hardened container:** non-root user, read-only root filesystem, all Linux capabilities dropped, `no-new-privileges`, health check on `/healthz`, log rotation, `restart: unless-stopped`.
- **Safe settings forced on:** signature checks on, Slack verification bypass off, approvals API token required, remediation `simulated` unless you set `OPSPILOT_REMEDIATION_MODE` (`dry_run`, or `kubernetes` where kubectl and a kubeconfig are available).
- **Secrets stay out of the image:** `.dockerignore` excludes `.env`; compose passes it at runtime.
- **Localhost only:** the port binds to `127.0.0.1:8000`. Slack works through Socket Mode with no public URL; put a reverse proxy or tunnel with TLS in front only if you need Jira/GitHub webhooks or the web UI from outside.

Approve from the web UI by opening `http://127.0.0.1:8000/approvals#token=<OPSPILOT_APPROVAL_API_TOKEN>` once.

Run a single worker: the SQLite checkpointer, JSON approval queue and Socket Mode connection are per-process. Scaling out needs a Postgres checkpointer and approvals table.

---

## CLI reference

| Command | Purpose |
|---------|---------|
| `opspilot run "ALERT: …"` | Run one incident end-to-end |
| `opspilot run --approve / --reject` | Auto-decide when HITL pauses |
| `opspilot eval` | Offline scenario harness |
| `opspilot eval-gates` | Provenance / policy / confidence gate suite |
| `opspilot serve` | HTTP + Slack Socket Mode (add `--tunnel` only without xapp token) |
| `opspilot doctor` | Print config / readiness tips |
| `opspilot smoke-slack` | Local Slack adapter smoke (no network) |
| `opspilot smoke-webhooks` | Jira/GitHub/tickets/logs adapter smoke |

Useful Make targets: `make test` · `make lint` · `make serve` · `make doctor`

---

## HTTP surface

| Method | Path | Notes |
|--------|------|-------|
| GET | `/healthz` | Liveness + integration flags |
| GET | `/approvals` | Web HITL queue (open `/approvals#token=…` once) |
| GET/POST | `/api/approvals…` | JSON list + decide |
| POST | `/slack/events` | Slack Events API |
| POST | `/slack/interactions` | Approve / Reject / context |
| POST | `/jira/webhook` · `/github/webhook` · `/tickets/webhook` · `/logs/webhook` | Signed ingest |

OpenAPI: `http://127.0.0.1:8000/docs` while the server is running. Details: **[docs/API.md](./docs/API.md)**

---

## Configuration (highlights)

Copy [`.env.example`](./.env.example) → `.env`:

| Variable | Purpose |
|----------|---------|
| `GROQ_API_KEY` | Free narrative enrichment / planning |
| `OPSPILOT_LLM_PLANNING_MODEL` | Planning model (default `openai/gpt-oss-20b`) |
| `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | Live Slack |
| `SLACK_APP_TOKEN` | `xapp-…` app-level token — Socket Mode (no tunnel) |
| `OPSPILOT_APPROVAL_API_TOKEN` | Required for the web approvals API (fails closed when unset) |
| `OPSPILOT_APPROVALS_ALLOW_UNAUTHENTICATED` | Local dev only: allow approvals API with no token |
| `OPSPILOT_PROTECTED_SERVICES` | CSV; writes to matching services always need a human (default `payment,billing,auth,database`) |
| `OPSPILOT_WEBHOOK_REQUIRE_SIGNATURES` | Reject unsigned webhooks (default `true`) |
| `OPSPILOT_REMEDIATION_MODE` | `simulated`, `dry_run` or `kubernetes` |
| `OPSPILOT_K8S_NAMESPACE` / `OPSPILOT_K8S_CONTEXT` | Cluster target for `kubernetes` mode |
| `OPSPILOT_K8S_LABEL_KEY` | Pod label matching the service name (default `app`) |
| `OPSPILOT_K8S_ALLOW_WRITES` | `true` lets restart/scale/rollback change the cluster; default is `--dry-run=server` |
| `OPSPILOT_SLACK_SKIP_REQUEST_VERIFICATION` | Local tunnel only if signature mismatch |

Real cloud actions: implement a tool and call `register_tool_override("restart_service", fn)` — see `opspilot/tools/executor.py`.

---

## Project layout

```
opspilot/
├── schemas.py                 # Pydantic v2 contracts
├── provenance_gate.py         # Evidence must resolve to ToolOutputs
├── policy_engine.py           # Tier 1 / 2 / 3
├── confidence_router.py       # Auto vs HITL vs escalate
├── graph.py                   # LangGraph + interrupt/resume
├── checkpoint.py              # SQLite / memory checkpointer
├── approval_queue.py          # Durable pending approvals
├── approvals_ui.py            # Web + API approvals
├── incident_intent.py         # Demo keywords → auto / HITL / escalate
├── server.py                  # Unified ingest FastAPI app
├── cli.py                     # opspilot entrypoint (`serve`, eval, …)
├── llm.py / llm_planner.py    # Groq enrichment + planning
├── guardrails.py              # Input/output checks
├── agents/                    # Eight specialised agents
├── tools/                     # Simulated registry + executor
└── integrations/              # slack (Socket Mode + HITL cards), jira, github, …
tests/                         # Unit + integration + adversarial suites
docs/                          # Architecture, API, go-live, contributing
```

Architecture deep-dive: **[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md)** · Contributing: **[docs/CONTRIBUTING.md](./docs/CONTRIBUTING.md)** · Changelog: **[CHANGELOG.md](./CHANGELOG.md)**

---

## Status

| Area | State |
|------|--------|
| Core pipeline + safety gates | Done |
| Slack live ingest + HITL buttons | Done (verified end-to-end) |
| Jira / GitHub / tickets / logs adapters | Done |
| Durable HITL + `/approvals` | Done |
| Groq enrichment / planning + guardrails | Done |
| Simulated / dry-run remediations | Done ($0) |
| Kubernetes remediation mode (kubectl) | Done; writes are server dry runs unless enabled |
| Production Docker + compose | Done (verified live) |
| CI: ruff, mypy strict, tests, retrieval gate | Done |
| Other clouds / Prometheus / APM | Plug in via `register_tool_override` |

---

## Stack

[LangGraph](https://github.com/langchain-ai/langgraph) · [LangChain](https://github.com/langchain-ai/langchain) · [Groq](https://console.groq.com) · [Pydantic v2](https://docs.pydantic.dev) · [FastAPI](https://fastapi.tiangolo.com/) · [slack-bolt](https://slack.dev/bolt-python/) · [structlog](https://www.structlog.org) · Python 3.11+

---

<div align="center">

MIT License · Built for safe agentic ops demos without a cloud bill

</div>
