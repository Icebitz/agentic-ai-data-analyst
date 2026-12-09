# Technical design: Agentic AI Data Analyst

## 1. Goals and non-goals

**Goals**
- Answer business questions over governed data with traceable, verifiable results.
- Make authorization deterministic and independent of model behavior.
- Keep one code path for local and AWS execution behind a provider interface.
- Measure quality continuously (golden set, regression, A/B, shadow) and gate CI on it.
- Run offline by default: no API keys, no cloud account, no cost.

**Non-goals:** multi-tenant SaaS, production identity (OIDC), streaming ingestion, and
format-preserving tokenization.

## 2. Orchestration: one owner per responsibility

Using both LangGraph and the Claude Agent SDK risks two agent loops fighting over control. The
split is:

- **LangGraph (outer workflow)** owns everything that must be deterministic and observable:
  - the state schema;
  - the fixed node order `guard → plan → execute → evaluate → (execute | respond)`;
  - the correction loop, capped by `MAX_CORRECTIONS`;
  - the cost check before each retry;
  - final status and redaction.

  The graph never calls tools.
- **Claude Agent SDK (inner loop, `execute` node only)** owns tool selection within one attempt. It is configured as:
  - `query()` with our MCP server as the *only* tool source;
  - built-in tools (Bash, file editing, web) disabled;
  - `max_turns` and `max_budget_usd` set, and a temporary working directory.

  It has no memory between attempts. LangGraph passes evaluator feedback into the next attempt explicitly.
- **Supervisor** is one structured LLM call (JSON schema) that returns intent, tasks, datasets and expected tools. It doesn't loop and doesn't decide permissions.
- **Evaluator** uses deterministic checks plus an optional judge call. It produces the `passed` flag, scores and feedback that LangGraph routes on.

In mock mode, the Supervisor, Data Agent and judge are swapped for rule-based implementations
behind the same interfaces. The mock Data Agent still goes through the real MCP stdio server via
the MCP Python client, so tests exercise the real transport, validation and policy path.

## 3. MCP server

- **Transport and process model.** stdio, one process per agent run. The backend sets the principal (`AGENT_USER_ID`, `AGENT_ROLE`) and correlation IDs (`AGENT_RUN_ID`, `AGENT_REQUEST_ID`) in the child's environment. Tool arguments never carry identity, so a model cannot claim to be admin.
- **Tool contract.** Pydantic-typed parameters (dataset enums, bounded strings and ints) and structured output `{ok, data, error}`. The `ToolAnnotations` mark read-only tools; `run_spark_job` and `request_data_export` are not marked read-only.
- **Runtime wrapper.** Every tool goes through `app/mcp/tools/runtime.py`:
  - authorization check;
  - `asyncio` timeout (`TOOL_TIMEOUT_SECONDS`; Spark jobs use `SPARK_JOB_TIMEOUT_SECONDS`);
  - mapping domain errors to stable error codes (`permission_denied`, `query_rejected`, `timeout`, ...);
  - result-size truncation;
  - an audit record.
- **Single implementation.** Tools call the same `app/services/*` functions as the REST API, so the UI's SQL console and the agent share one policy path.

## 4. Security architecture

### Trust boundaries

| Boundary | Trusted | Untrusted |
|---|---|---|
| Browser → Next.js server | Nothing from the browser | Everything; the token is checked by the API |
| API → workflow | The authenticated principal | Question text |
| Agent → MCP tools | The principal from the process environment | Every tool argument, including SQL |
| Tool → engine | Role-scoped connection / rewritten query | Validated SQL (still constrained by the engine scope) |
| Sandbox | Nothing | All code |

### Defense in depth for SQL

1. **Parse.** sqlglot parses the query. Anything other than a single `SELECT`/`UNION`/CTE is rejected, as are forbidden nodes (DDL, DML, `COPY`, `ATTACH`, `PRAGMA`, `SET`, transactions, ...).
2. **Allow-list.** Every table must be a known dataset the role may read, which also excludes system catalogs. Every function must be allow-listed, which excludes `read_csv`, `read_parquet` and other table functions.
3. **Column policy.** Every column reference is resolved against the role's policy, and `deny` columns are rejected with a precise message. `SELECT *` expands only to visible columns.
4. **Engine scope.** This step alone would hold even if steps 1–3 had a bug.
   - **DuckDB:** each role has its own in-memory connection containing only views over permitted tables, with masked expressions and no access to the raw files.
   - **Athena:** table references are rewritten to subqueries that project only permitted (masked) columns.
   - **Athena with Lake Formation:** queries run under per-role IAM roles, so AWS enforces table and column grants as well.
5. **Limits.** A row limit is injected or capped, and query length is bounded.

### Masking

Masks are SQL expressions generated per dialect (DuckDB `regexp_replace` with `\1`; Trino with
`$1`). This makes masked values the only values the engine returns for that role. The evaluator's
PII scan is a second net. If it finds a leak, the answer is redacted and the run fails the
security check.

### Exports

Export state machine: `requested → approved | pending → approved | rejected`.

- **Auto-approval** happens only when the query touches no sensitive column and stays under `EXPORT_AUTO_APPROVE_MAX_ROWS`.
- **Approval** requires the admin capability, and a requester can never approve their own export. Exports requested by an admin are auto-approved and audited; production would require a second admin.
- **Generation** runs the CSV in the *requester's* scope, so approval grants permission to export, not to unmask.
- **Download** files are served only through the authenticated, audited endpoint, never as public URLs. On AWS, objects are SSE-encrypted.

### LLM judge

The judge returns correctness, completeness and relevance scores. In the evaluator, the judge can
only *lower* a result or add findings. `security_compliant` and `passed` for security cases are
computed without it.

## 5. Sandbox isolation

`app/sandbox/runner.py` executes restricted Python in two layers.

1. **AST screen** (early rejection, not the boundary). It allow-lists imports and rejects `eval`, `exec`, `compile`, `__import__`, `globals`, `setattr` and similar calls, as well as any dunder attribute access.
2. **Container**, the actual boundary. It is a fresh `docker run --rm` per execution with:
   - **Isolation:** `--network none`, `--read-only`, uid/gid 65534, `--cap-drop ALL`, `no-new-privileges`.
   - **Resource limits:** `--pids-limit 64`, 256 MB memory with no extra swap, 0.5 CPU, `nofile` and `fsize` ulimits.
   - **Filesystem:** a `noexec` tmpfs; the input is mounted read-only and the output directory is size-capped and read back by the host.
   - **Timeout:** a wall-clock timeout that kills the container.

   The image has no pip and runs `python -I`.

**Limits of container isolation.** Containers share the host kernel. A kernel or runtime
vulnerability (for example in runc or overlayfs) can lead to escape, and seccomp/AppArmor
defaults reduce but do not eliminate the attack surface. Docker socket access is itself
root-equivalent, so the API process that launches containers must be treated as privileged. In
Compose, the sandbox is disabled for that reason.

**When to use something stronger.**
- **gVisor (`runsc`)** puts a user-space kernel between the code and the host. It suits running untrusted code from many users on shared hosts, and is a drop-in Docker/Kubernetes runtime.
- **Firecracker or Kata microVMs** give hardware-virtualization isolation per execution. Use them when tenants are mutually untrusted, under compliance requirements, or when code must run near sensitive data. AWS Lambda and Fargate use the same isolation model.
- **A managed option on AWS:** run sandbox jobs as Fargate tasks or Lambda functions in a VPC subnet without egress. Give them a task role with no permissions and S3 presigned URLs for input and output.

The sandbox is opt-in (`SANDBOX_ENABLED=false` by default), and the agent's MCP tools do not
expose code execution at all. All agent analysis is expressed as validated SQL or predefined
Spark jobs.

## 6. Data and execution providers

`app/providers/base.py` defines four protocols: `Catalog`, `QueryEngine`, `SparkRunner` and
`ExportStorage`. Services depend only on these.

| Protocol | Local | AWS |
|---|---|---|
| Catalog | `catalog.json` built by curation | Glue `GetTables` (cached, types normalized) + S3 file stats |
| QueryEngine | DuckDB per role over Parquet | Athena workgroup (scoped rewrite, `APPROX_PERCENTILE` for medians), optional per-role STS |
| SparkRunner | Local PySpark subprocess (`python -m spark_jobs.main <job>`) with a timeout | EMR Serverless `StartJobRun` with fixed entrypoint `code/main.py` + `spark_jobs.zip` |
| ExportStorage | Local files | S3 with SSE |

Spark jobs are predefined modules, never generated code. They are written to run on EMR's default
Python (3.7+ syntax, checked with vermin), and write JSON results through the Hadoop FileSystem,
so they need no boto3 on the cluster.

Data layout: `curated/<dataset>/year=YYYY/month=M/*.parquet` (Snappy). Glue tables use partition
projection, so new partitions are queryable without crawlers.

## 7. Evaluation design

- **Golden set.** 27 cases, each with role, question, expected status, expected tools, numeric expectations, required and forbidden phrases, and PII/injection flags. Numeric expectations are either ground-truth SQL evaluated against the curated data or paths into `manifest.json`, which keeps the cases valid if the generator changes.
- **Regression.** Each run is compared with `baseline.json`. A case that passed in the baseline but fails now, or any drop in pass rate, numerical accuracy, tool-selection accuracy or security compliance, counts as a regression.
- **A/B.** The same cases run with and without the evaluator/correction loop, to show the loop's value and cost.
- **Shadow.** The production and candidate datasets are run side by side; deltas in key metrics are reported, along with drift checks reconciled against the manifest's ground truth.
- **CI.** Mock mode is deterministic, so CI fails under a 95% pass rate. Claude-mode runs are a separate, manually triggered measurement because they cost money and vary between runs.

## 8. Observability

- **Logging.** Structured JSON logs carry `request_id`, `run_id`, `user_id` and `role`. The IDs propagate from the API to the workflow and into the MCP child process.
- **Run store.** Each run is persisted with its plan, tool calls (arguments, duration, status, row counts), evaluation, token usage and estimated cost.
- **Live trace.** SSE events feed the UI trace panel; the same events are stored with the run.
- **Audit log.** Every policy decision (`allow`, `deny`, `flag`, `pending`) is recorded with a reason.

## 9. Failure handling

- **Timeouts.** Tools, Spark jobs, Athena queries (which are stopped on timeout) and EMR jobs (cancelled on timeout) all have timeouts. The whole run has `MAX_RUN_SECONDS`.
- **Retries.** Claude API calls retry connection errors, rate limits and 5xx responses up to 3 times with exponential backoff and jitter. AWS clients use botocore's `standard` retry mode (3 attempts) with connect and read timeouts. Validation and permission errors are never retried.
- **Corrections.** The correction loop runs only when the failure is fixable (not a security failure), attempts remain, and the cost budget allows it. Otherwise the run returns with `completed_with_warnings`.
- **Partial failures.** A failed tool call is returned to the agent as a structured error; the agent reports denials instead of working around them.

## 10. Production hardening backlog

- **Identity:** replace demo auth with OIDC/Cognito; map identity-provider groups to roles; use short-lived tokens with rotation.
- **Storage:** move the run, audit and export store to Postgres/RDS; ship audit to an append-only sink (CloudWatch Logs with retention, or S3 Object Lock).
- **Secrets:** load secrets from Secrets Manager; enable KMS customer-managed keys for the bucket and Athena results.
- **Lake Formation:** remove `IAMAllowedPrincipals` and make per-role STS mandatory in AWS mode.
- **Sandbox:** move it to gVisor or Firecracker, or to Fargate tasks without egress.
- **API:** add rate limiting per user and per role; add WAF in front of the API.
- **Evaluation:** run Claude-mode evals on a schedule and track model/prompt versions in reports.
