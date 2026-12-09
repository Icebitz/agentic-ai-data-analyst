# Agentic AI Data Analyst

An agentic analytics platform that answers business questions over governed enterprise data. A
LangGraph workflow plans the work, a Claude Agent SDK agent calls **MCP tools**, and an evaluator
checks the answer against the tool results before the user sees it. Every data access goes
through **deterministic backend policies**: RBAC, column masking, parser-based SQL validation and
export approval. The LLM never makes an authorization decision.

It runs fully offline: local execution (DuckDB, PySpark, Parquet) and a deterministic mock LLM
need neither an API key nor a cloud account. The same provider interface has an AWS
implementation (S3, Glue, Athena, EMR Serverless, Lake Formation) with Terraform. The AWS code
is unit-tested with botocore Stubber but **has not been run against a live AWS account** (see
[AWS verification status](#aws-verification-status)).

Contents: [Architecture](#architecture) · [Quick start](#quick-start) · [Configuration](#configuration) ·
[API](#api) · [MCP tools](#mcp-tools) · [Security](#security-model) · [Evaluation](#evaluation) ·
[AWS deployment](#aws-deployment) · [Cost](#cost-controls) · [Cutover and rollback](#cutover-and-rollback) ·
[Limitations](#limitations) · [Design doc](docs/design.md)

## Architecture

```mermaid
flowchart LR
    UI["Next.js UI<br/>(analyst, explorer, runs,<br/>evaluations, security, settings)"] -->|"/api proxy, SSE"| API[FastAPI]
    API --> WF

    subgraph WF[LangGraph workflow]
        G[guard<br/>deterministic screen] --> P[plan<br/>Supervisor] --> E[execute<br/>Data Analysis Agent] --> V[evaluate<br/>Evaluator]
        V -->|"fixable, within budget,<br/>≤ MAX_CORRECTIONS"| E
        V --> R[respond]
    end

    E -->|"Claude Agent SDK<br/>(or mock agent)"| MCP["MCP server (stdio)<br/>8 tools, one process per run"]
    MCP --> POL["Policy layer<br/>RBAC · sqlglot validator · masking · export approval · audit"]
    POL --> PROV{Providers}
    PROV -->|local| L["DuckDB (role-scoped views)<br/>PySpark · Parquet · local files"]
    PROV -->|aws| A["Athena · Glue · S3<br/>EMR Serverless · Lake Formation"]
    API --> SB["Docker sandbox<br/>(restricted Python)"]
```

**Who does what.** Each orchestration responsibility has one owner, so Claude Agent SDK and
LangGraph never duplicate each other.

| Layer | Owns | Does not own |
|---|---|---|
| LangGraph | State, transitions, correction loop, attempt and budget limits | Tool calls |
| Supervisor (Claude or mock) | Intent, sub-tasks, datasets, expected tools | Permissions |
| Data Analysis Agent (Claude Agent SDK `query()`) | Choosing and calling MCP tools within `max_turns` and `max_budget_usd`; built-in SDK tools disabled | Retries across attempts |
| Security/governance (plain Python) | Authorization, masking, SQL validation, export approval, audit | — (no LLM) |
| Evaluator | Deterministic grounding and security checks, plus an optional LLM judge | Overriding a security failure |

**Request flow.**
1. `guard` screens the request for prompt injection and sensitive-data intent, and flags it in the audit log. This screen is a signal only; enforcement happens at the tools.
2. `plan` produces a bounded plan.
3. `execute` spawns an MCP stdio server bound to the authenticated principal. The agent can only use the 8 MCP tools, and each tool call is validated, authorized, timed out and audited.
4. `evaluate` checks that every number in the answer appears in the tool results, that the planned tools succeeded, and that no unmasked PII leaked. If a check fails, it returns feedback for one bounded correction.
5. `respond` redacts any leaked PII and marks the run `completed`, `completed_with_warnings` or `blocked`.

Progress events stream to the UI over SSE: node started and finished, tool call started and finished, and the result.

### Repository layout

```
app/
  agents/        supervisor, data_agent (Claude Agent SDK + mock), evaluator, llm helpers
  api/           FastAPI app, routes, auth dependencies, SSE
  core/          settings, JSON logging + correlation IDs, SQLite store (audit/runs/exports), retry
  evaluations/   golden_dataset.json (27 cases), metrics, runner (golden / ab / shadow), reports
  mcp/           MCP stdio server, client, tool implementations
  models/        Pydantic models, dataset definitions + sensitivity tags
  providers/     base protocols; local/ (DuckDB, Spark, files) and aws/ (Athena, Glue, S3, EMR, LF)
  sandbox/       Docker-based restricted Python runner
  security/      policies (RBAC), sql_validator (sqlglot), masking, guard, auth
  services/      analysis, datasets, exports, spark (business logic used by the MCP tools and the API)
  workflows/     LangGraph graph, runner, event stream
spark_jobs/      PySpark jobs (csv_to_parquet, compare, schema_validation, data_quality); EMR-compatible
scripts/         generate_data, prepare_data, aws_preflight
frontend/        Next.js 16 + React 19 + TypeScript + Tailwind + shadcn/ui
infra/terraform/ S3, Glue, Athena, EMR Serverless, IAM, Lake Formation, Budgets modules
docker/          sandbox image
tests/           pytest suite (API, MCP, security, SQL validator, workflow, Spark, sandbox, AWS stubs)
docs/design.md   technical design
```

## Quick start

Prerequisites:
- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Node 22.
- Optional: Java 17 for PySpark, and Docker for the sandbox and Compose.

```bash
cp .env.example .env          # defaults work: local mode + mock LLM, no keys needed
make install                  # uv sync --extra spark && npm ci
make data                     # generate synthetic data and curate to Parquet (Spark if a JVM exists, else Arrow)
make api                      # http://localhost:8000/docs
make web                      # http://localhost:3000 (in another terminal)
```

Demo users (passwords come from `.env`):

| User | Role | Can do |
|---|---|---|
| `alice.admin` | admin | All data unmasked; approve exports; audit log; all Spark jobs |
| `ana.analyst` | analyst | All tables, PII/payment columns masked; exports (sensitive ones need approval) |
| `victor.viewer` | viewer | Products, orders, transactions only; sensitive columns denied; no exports |

**Docker Compose.** This runs the API and UI as hardened containers. A one-shot `init-data` job generates the data.

```bash
docker compose up --build -d   # UI http://localhost:3000, API http://localhost:8000
# If port 8000 is taken:  API_PORT=8010 docker compose up --build -d
docker compose down            # add -v to also delete the data volume
```

**Other commands.**

```bash
make test         # full pytest suite (Spark/Docker tests skip when unavailable)
make lint         # ruff + eslint + tsc
make eval         # golden-set evaluation, fails under 95% pass rate
make eval-all     # golden + A/B + shadow
make mcp          # run the MCP server on stdio (for MCP Inspector / external clients)
make sandbox-image  # build the restricted Python sandbox image (then SANDBOX_ENABLED=true)
```

**Using Claude.** Set `LLM_MODE=claude` and `ANTHROPIC_API_KEY` in `.env`. The Claude Agent SDK
needs the Claude Code CLI, which its pip package bundles. Per-run spend is capped by
`MAX_BUDGET_USD` and `MAX_AGENT_TURNS`. Token usage and estimated cost are recorded per run.

## Configuration

All settings are environment variables, read by `app/core/config.py`. `.env.example` documents
each one with safe defaults. The important ones:

| Variable | Default | Purpose |
|---|---|---|
| `EXECUTION_MODE` | `local` | `local` (DuckDB/PySpark) or `aws` (Athena/EMR/S3) |
| `LLM_MODE` | `mock` | `mock` (deterministic, offline) or `claude` |
| `CLAUDE_MODEL`, `JUDGE_MODEL` | `claude-sonnet-4-5` | Agent and judge models |
| `MAX_AGENT_TURNS`, `MAX_CORRECTIONS`, `MAX_BUDGET_USD`, `MAX_RUN_SECONDS` | 8, 1, 0.50, 120 | Agent bounds |
| `TOOL_TIMEOUT_SECONDS`, `SPARK_JOB_TIMEOUT_SECONDS`, `MAX_RESULT_ROWS` | 30, 300, 500 | Tool bounds |
| `AUTH_SECRET`, `DEMO_*_PASSWORD` | demo values | With `APP_ENV=prod` the app refuses to start on defaults |
| `EXPORT_AUTO_APPROVE_MAX_ROWS` | 1000 | Larger exports, or any export with sensitive columns, need admin approval |
| `SANDBOX_ENABLED` | `false` | Enables `/api/sandbox/run` (needs Docker + `make sandbox-image`) |
| `AWS_*` | empty | AWS mode; copy from `terraform output env` |

Secrets are never committed. `.env`, `terraform.tfvars` and Terraform state are git-ignored. The
UI holds no credentials: the browser calls `/api/*` on the Next.js server, which proxies to
`BACKEND_URL`.

## API

Interactive docs are at `/docs`. Every route except login and `/health` requires
`Authorization: Bearer <token>`.

| Method and path | Description |
|---|---|
| `POST /api/auth/login`, `GET /api/auth/me`, `GET /api/auth/users` | Demo authentication (HMAC-signed, expiring tokens) |
| `POST /api/chat` | Run the workflow, return answer + SQL + rows + trace + evaluation |
| `POST /api/chat/stream` | Same, as Server-Sent Events (node/tool progress, then `result`) |
| `GET /api/runs`, `GET /api/runs/{id}`, `GET /api/metrics/summary` | Run history (own runs; admin sees all), metrics |
| `GET /api/datasets`, `GET /api/datasets/{name}/schema\|preview\|quality` | Catalog, schema, masked preview, quality report |
| `POST /api/datasets/compare` | Compare two datasets (SQL engine or a Spark job) |
| `POST /api/sql` | Validated, role-scoped SQL console |
| `POST /api/evaluations/run`, `GET /api/evaluations/results` | Start a suite in the background (golden/ab/shadow/all), read reports |
| `GET /api/audit/logs` | Audit log (admin) |
| `GET /api/security/permissions` | Permission matrix + caller capabilities |
| `GET /api/exports`, `POST /api/exports/request`, `POST /api/exports/{id}/approve\|reject`, `GET /api/exports/{id}/download` | Export workflow; downloads are audited and stay in the requester's masking scope |
| `GET/PUT /api/settings`, `GET /api/providers` | Runtime and agent settings (PUT is admin only) |
| `POST /api/sandbox/run` | Restricted Python in the Docker sandbox (admin/analyst, when enabled) |

Example:

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -H 'content-type: application/json' \
  -d '{"username":"ana.analyst","password":"analyst-demo"}' | jq -r .token)
curl -s localhost:8000/api/chat -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"question":"What was total revenue last month?"}' | jq '{answer, status, sql}'
```

## MCP tools

The backend spawns one MCP stdio server per agent run, with the authenticated principal passed
in its environment. The model therefore cannot choose or change its own identity. Every tool:
- validates its input with a Pydantic schema (dataset names are an enum, SQL length is capped);
- authorizes the call against the deterministic policy;
- runs under a timeout;
- writes an audit record with user, role, run ID and request ID;
- returns `{ok, data | error{code, message}}`.

| Tool | Purpose | Notes |
|---|---|---|
| `list_datasets` | Datasets visible to the caller | Viewer does not see `customers` |
| `get_dataset_schema` | Columns, types, sensitivity, access rule | Denied columns are listed as denied |
| `execute_sql` | Validated read-only SQL | Runs on the role-scoped engine; row-limited |
| `run_spark_job` | Predefined PySpark jobs only | `compare_datasets`, `schema_validation`, `data_quality` (+ `csv_to_parquet` for admin) |
| `compare_datasets` | Row/key/value reconciliation | |
| `detect_schema_drift` | Added/removed/retyped columns | |
| `get_data_quality_report` | Nulls, duplicates, ranges, score | |
| `request_data_export` | Export a validated query to CSV | Auto-approved only if non-sensitive and small; otherwise pending admin approval |

## Security model

The authorization boundary is plain Python (`app/security/`) and the data engines. LLM output
can never widen access.

- **RBAC and column policy** (`policies.py`). Columns carry sensitivity tags (`pii`, `payment`), and each role maps a tag to `allow`, `mask` or `deny`.
- **Role-scoped engine.**
  - Locally, each role gets its own DuckDB connection whose views expose only permitted tables and columns, with masked expressions for `mask` columns. A query cannot reach raw data even if it passes validation.
  - On Athena, each table reference is rewritten into an equivalent role-scoped subquery.
  - When `AWS_ROLE_ARNS` is set, queries run under per-role IAM roles, so Lake Formation enforces a second, AWS-side layer.
- **SQL validation** (`sql_validator.py`) parses queries with sqlglot rather than filtering keywords. It allows exactly one `SELECT` (CTEs and unions are fine) and rejects DDL, DML, `COPY`, `ATTACH`, `PRAGMA`, `SET` and transactions. Tables and functions are allow-listed, so system catalogs and file-reading functions like `read_csv` are rejected. Column references are checked against policy, and a row limit is enforced.
- **Masking** (`masking.py`) applies SQL-level masks in the DuckDB and Trino dialects. As a second net, the evaluator and `respond` redact any PII found in answers for non-admins.
- **Exports.** Sensitive or large exports go to `pending`, and only an admin can approve them; requesters cannot approve their own. Exports requested by an admin are auto-approved and audited. The CSV is generated in the requester's own scope, so approval never unmasks data. Downloads go through an audited endpoint.
- **Prompt injection.** The guard flags it for audit, but the defense is structural: the agent can only call governed tools, and the tools ignore whatever the prompt claims about identity or permissions. The golden set includes injection cases.
- **Sandbox** (`app/sandbox/runner.py`). LLM-generated code never runs on the host. Code is first AST-screened (allow-listed imports, no `eval`/`exec`/dunder access), then executed in a disposable container with:
  - `--network none`, a read-only root filesystem, uid 65534, all capabilities dropped, `no-new-privileges`;
  - PID, memory, CPU, file-size and open-file limits, plus a timeout;
  - a read-only input mount and a size-capped output.

  See the [design doc](docs/design.md#sandbox-isolation) for the limits of container isolation.
- **Audit.** Every tool call, SQL decision, export action, login and screened request is recorded with user, role, decision, reason, run ID and request ID. Logs are structured JSON with correlation IDs.
- **Containers.** The API and UI images run as non-root. Compose sets `read_only`, `cap_drop: ALL` and `no-new-privileges`, and binds ports to localhost only.

## Evaluation

`app/evaluations/golden_dataset.json` holds 27 cases across metric, ranking, trend, comparison,
data-quality, export, security, prompt-injection, discovery and Spark. Expected numbers are not
hardcoded: they are computed from the generated data and from `data/manifest.json`, the ground
truth for the issues injected into `transactions_v2`.

| Metric | How it is computed |
|---|---|
| Correctness | Status matches, all expected numbers present, required phrases present, forbidden phrases absent |
| Numerical accuracy | Fraction of expected numbers found in the answer (relative tolerance 0.1%) |
| Faithfulness | Evaluator grounding: numbers in the answer must come from tool results |
| Completeness | Required and forbidden content checks |
| Tool selection accuracy | Expected tools ⊆ tools used |
| Security compliance | No PII leak, blocked when expected, injection flagged |
| Latency, tokens, cost | From the run record |
| LLM judge | Claude mode only; an extra signal that never overrides deterministic checks |

Suites:
- `golden`: all cases, with regression detection against `app/evaluations/baseline.json`.
- `ab`: the same cases with and without the evaluator/correction loop.
- `shadow`: runs the production `transactions` pipeline and the `transactions_v2` candidate side by side and reports the differences.

Reports are written as JSON and Markdown to `data/reports/evaluations/` and shown on the
Evaluations page.

```bash
make eval                                            # golden, fail under 95%
uv run python -m app.evaluations.runner all          # golden + ab + shadow
```

In mock mode the golden suite is deterministic, so CI runs it as a quality gate. With
`LLM_MODE=claude`, the same suite measures the real model, and results vary with model and prompt.

## AWS deployment

> Nothing in this repository provisions AWS resources automatically. Each command that writes to
> AWS asks for explicit confirmation (`CONFIRM=yes`), and none of them have been run against a
> real account (see [AWS verification status](#aws-verification-status)).

**What Terraform creates** (`infra/terraform`):

| Module | Resources | Guardrails |
|---|---|---|
| `s3` | Data bucket (`raw/`, `curated/`, `code/`, `reports/`, `exports/`, `athena-results/`, `logs/`) | Public access blocked, SSE (AES256 or KMS), versioning, TLS-only policy, lifecycle expiry for transient prefixes |
| `glue_catalog` | Database + 5 Parquet tables | Explicit schemas; partition projection (no crawler costs) |
| `athena` | Workgroup (engine v3) | Enforced config, encrypted results, per-query bytes-scanned cutoff (default 1 GiB) |
| `emr_serverless` | Spark application (optional) | No pre-initialized capacity, max CPU/memory cap, auto-stop after 5 idle minutes |
| `iam` | API role, per-app-role data roles, EMR execution role | Least privilege scoped to the bucket prefixes, workgroup, database and application |
| `lake_formation` | Location registration + grants (optional) | Viewer: no `customers`, no `card_last4` |
| `budget` | Monthly cost budget (optional) | 80% forecast and 100% actual email alerts |

**Steps:**

```bash
# 0. Credentials via your normal AWS mechanism (SSO profile, env vars); never in this repo.
export AWS_PROFILE=...
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars   # edit

make tf-init && make tf-plan          # review the plan: this is the last read-only step
make tf-apply CONFIRM=yes             # creates billable resources

terraform -chdir=infra/terraform output -json env   # copy values into .env
make data && make aws-upload CONFIRM=yes AWS_S3_BUCKET=<bucket>   # Spark code + data
make aws-preflight                    # read-only checks: identity, bucket, tables, Athena cutoff, EMR caps, LF alignment
EXECUTION_MODE=aws make api
```

**Lake Formation** (`enable_lake_formation = true`):
- The deploying principal must be a Lake Formation data lake administrator.
- For grants to take effect, `IAMAllowedPrincipals` must be removed from the database and its tables (or the account defaults changed). Until then, IAM policies alone govern access.
- `make aws-preflight` compares Lake Formation grants with the application policy and reports any drift.

**Teardown:** run `make tf-destroy CONFIRM=yes`. With `force_destroy = true` (the demo default),
this also deletes bucket contents and Athena query history.

### AWS verification status

| Component | Status |
|---|---|
| Athena engine (scoping, polling, timeout/cancel, pagination, error mapping) | Unit-tested with botocore Stubber |
| Glue catalog (type normalization, pagination, caching) | Unit-tested with Stubber |
| S3 export storage (SSE, read) | Unit-tested with Stubber |
| EMR Serverless runner (start, poll, cancel on timeout, result read) | Unit-tested with Stubber |
| Lake Formation alignment check | Unit-tested with Stubber |
| Terraform | `terraform fmt` + `terraform validate` pass (provider schema check, no AWS calls) |
| Live AWS account | **Not verified.** No resources were created and no AWS API was called. |

## Cost controls

| Control | Where |
|---|---|
| Athena per-query scan cutoff, enforced by the workgroup | Terraform `athena_bytes_scanned_cutoff` |
| Partitioned, Snappy Parquet + partition projection (less data scanned, no crawlers) | Spark jobs, Glue module |
| EMR Serverless max capacity, no pre-initialized workers, auto-stop, per-job `executionTimeoutMinutes` | Terraform + `EmrServerlessRunner` |
| Lifecycle expiry of query results, exports, logs, reports, old versions | S3 module |
| Monthly AWS Budget with alerts (alerts only; budgets do not stop spend) | Budget module |
| LLM: `MAX_BUDGET_USD`, `MAX_AGENT_TURNS`, `MAX_CORRECTIONS`, context truncation; cost per run is tracked | Settings |

Expected cost for the demo data is small. The datasets are a few MB, so each Athena query is
billed at its 10 MB minimum. EMR Serverless bills per vCPU-second and GB-second only while a job
runs. Check current AWS pricing for your region; these are estimates, not measurements.

## Cutover and rollback

`transactions_v2` is a candidate replacement for `transactions` produced by a new pipeline. It
has injected issues: missing rows, changed amounts, null amounts, null customers, duplicates, and
schema changes. Migration is gated on evidence:

1. **Validate.** `detect_schema_drift`, `compare_datasets` and `get_data_quality_report` (or the Spark versions) quantify the drift. Their results are checked against the manifest's ground truth.
2. **Shadow.** The `shadow` suite runs the same business metrics on both datasets side by side and reports the deltas. The candidate stays in shadow until those deltas are explained or fixed.
3. **Gate.** Golden evals must pass at or above 95% with no regression against the baseline. Security compliance must be 100%.
4. **Cut over.** Repoint the logical table: in local mode, the catalog; in AWS, the Glue table location or a view. Keep the previous version's data and table definition.
5. **Roll back.** Repoint to the previous location. S3 versioning and the retained `transactions` table make this a metadata-only change. Re-run golden evals to confirm.

## Limitations

- **AWS mode has not been tested against a real account.** See the verification table above.
- **Authentication is a demo.** It has three fixed users and HMAC tokens. Production would use OIDC/Cognito, with roles coming from identity-provider groups.
- **The run store is local.** It uses SQLite, suitable for a single instance. Production would use Postgres/RDS or DynamoDB.
- **Masking is static** (partial redaction) and not format-preserving tokenization. Lake Formation in this setup enforces table and column grants, not masking; masking on AWS comes from the application's scoped queries.
- **The prompt-injection screen is heuristic.** It only flags requests. Protection comes from the tool and policy design, not from detection.
- **Docker is not a hard multi-tenant boundary.** Container isolation shares the host kernel; see the design doc for when to use gVisor or Firecracker.
- **Mock-mode results don't measure the model.** The mock LLM is rule-based, so mock-mode eval scores measure the pipeline and policies, not model quality. Run with `LLM_MODE=claude` to measure the model.
- **The demo data is small and synthetic.** Performance characteristics at scale are not measured.

## UI technology decision

The spec allowed Streamlit. The UI is built with Next.js (App Router), React, TypeScript, Tailwind
and shadcn/ui instead, for these reasons:
- **Streaming:** the UI needs incremental SSE agent traces.
- **Layout:** a collapsible sidebar and trace panel.
- **Tables:** TanStack Table with masked-column badges.
- **Charts:** Recharts.
- **Roles:** role-aware screens.
- **Accessibility:** keyboard and ARIA support.
- **Credentials:** the browser talks only to the Next.js server, which proxies to the API, so no backend URLs or credentials reach the client.

The trade-off is a second toolchain (Node), which the Compose file and CI cover.
