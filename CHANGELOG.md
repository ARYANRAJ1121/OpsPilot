# Changelog

## 1.3.0 — 2026-12-11

### Production
- Production Docker image and docker compose: non-root, read-only root filesystem,
  dropped capabilities, health check, durable volume for checkpoints and approvals
- `kubernetes` remediation mode: live kubectl reads (pods, logs, deployments, rollout
  history); restart/scale/rollback run as server-side dry runs unless
  `OPSPILOT_K8S_ALLOW_WRITES=true`; high-risk tools never run live; metrics/APM report
  `unavailable` instead of fake data
- Live tool failures are recorded as execution failures, not successes

### Safety
- Approvals API fails closed without a token; constant-time comparison; token kept out of URLs
- Policy tiers escalate on dangerous parameters (scale to 0, majority throttle, auth/payment
  endpoints, protected services, invalid parameters)
- Differential diagnosis with supporting/contradicting evidence and margin-based confidence

### Quality
- mypy strict clean and enforced in CI; ruff clean
- Retrieval eval grows from 5 to 15 cases with new runbooks and postmortems; CI fails on
  recall or MRR regression
- Evaluation fixtures are no longer indexed into the knowledge corpus
- Hermetic tests (no live LLM calls); declared the missing `aiohttp` dependency

## 1.2.0 — 2026-09-27

### Knowledge and evaluation
- Real local hybrid RAG across runbooks, postmortems, deployment history, and incidents
- Query rewriting, metadata filters, BM25/vector rank fusion, reranking, and citable chunk IDs
- Evidence graph fields plus verified diagnosis hypotheses
- Retrieval evaluation (Recall@K, Precision@K, MRR, NDCG) and a generated 100-case benchmark
- Trace metadata for request/model/prompt version, tool calls, document IDs, tokens, and cost

## 1.1.1 — 2026-09-16

### Slack
- **Socket Mode** (`SLACK_APP_TOKEN`) so Slack talks to `opspilot serve` with no tunnel
- **Demo intents** — `need approval`, `delete production`, `escalate`, `flush cache` hit different gated outcomes
- Distinct Slack cards for auto-execute, HITL, escalate; HITL buttons clear after Approve/Reject
- `opspilot serve [--tunnel]` and `start.ps1`

## 1.1.0 — 2026-09-10

### Observability & gates
- Optional **Langfuse** tracing (`opspilot[observability]`) around incident runs, gates, and tools
- **Gate eval suite** — `opspilot eval-gates` for provenance / policy / confidence cases
- **Pydantic validation** on all tool call parameters before execution

### Deploy
- Cloud deploy guide for **GCP Cloud Run** and **AWS App Runner / ECS** (`docs/DEPLOY_CLOUD.md`, `deploy/`)

## 1.0.1 — 2026-08-30

### Packaging & ops
- MIT `LICENSE`, GitHub Actions CI, `Makefile`, `Dockerfile`
- Package version `1.0.1` exposed as `opspilot.__version__`

### Hardening
- Default `OPSPILOT_WEBHOOK_REQUIRE_SIGNATURES=true`
- Approvals HTML UI enforces `OPSPILOT_APPROVAL_API_TOKEN` when set
- `opspilot doctor` warns on open webhooks / open approvals UI
- `opspilot smoke-webhooks` offline adapter smoke

### Docs
- `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/CONTRIBUTING.md`
- README synced to real layout and CI badge

## 1.0.0 — 2026-08-29

- Unified ingest server (Slack, Jira, GitHub, tickets, logs)
- Durable SQLite HITL + JSON approval queue + `/approvals` UI
- Groq enrichment / planning with heuristic fallback
- Simulated remediation executor with override hooks
- Free Slack + Groq go-live guide
