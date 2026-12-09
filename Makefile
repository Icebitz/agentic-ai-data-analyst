SHELL := /bin/bash
.DEFAULT_GOAL := help

PY       := uv run
TF_DIR   := infra/terraform
API_PORT ?= 8000
WEB_PORT ?= 3000

.PHONY: help
help: ## List targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- setup
.PHONY: install
install: ## Install backend (with PySpark) and frontend dependencies
	uv sync --extra spark
	cd frontend && npm ci

.PHONY: data
data: ## Generate synthetic datasets and curate them (PySpark if available, else Arrow)
	$(PY) python scripts/prepare_data.py --engine auto

.PHONY: data-spark
data-spark: ## Curate with PySpark explicitly (requires a JVM)
	$(PY) python scripts/prepare_data.py --engine spark

.PHONY: sandbox-image
sandbox-image: ## Build the hardened sandbox image
	docker build -f docker/sandbox.Dockerfile -t agentic-analyst-sandbox:latest docker

# ---------------------------------------------------------------- run
.PHONY: api
api: ## Run the API with reload
	$(PY) uvicorn app.api.main:app --reload --port $(API_PORT)

.PHONY: web
web: ## Run the Next.js dev server (proxies /api to the API)
	cd frontend && BACKEND_URL=http://localhost:$(API_PORT) npm run dev -- --port $(WEB_PORT)

.PHONY: mcp
mcp: ## Run the MCP server on stdio (expects AGENT_USER_ID/AGENT_ROLE/AGENT_RUN_ID/AGENT_REQUEST_ID)
	$(PY) python -m app.mcp.server

.PHONY: up
up: ## Build and start the local stack with docker compose
	docker compose up --build -d
	@echo "UI: http://localhost:$(WEB_PORT)   API docs: http://localhost:$(API_PORT)/docs"

.PHONY: down
down: ## Stop the local stack
	docker compose down

# ---------------------------------------------------------------- quality
.PHONY: lint
lint: ## Ruff lint + format check, frontend lint + typecheck
	$(PY) ruff check .
	$(PY) ruff format --check .
	cd frontend && npm run lint && npx tsc --noEmit

.PHONY: format
format: ## Auto-format Python
	$(PY) ruff check --fix .
	$(PY) ruff format .

.PHONY: test
test: ## All tests (Spark and Docker tests skip if the runtime is unavailable)
	$(PY) pytest -q

.PHONY: test-fast
test-fast: ## Tests without Spark/Docker
	$(PY) pytest -q -m "not spark and not docker"

.PHONY: eval
eval: ## Golden-set evaluation (deterministic in mock mode); fails under 95% pass rate
	$(PY) python -m app.evaluations.runner golden --fail-under 0.95

.PHONY: eval-all
eval-all: ## Golden + A/B + shadow evaluations
	$(PY) python -m app.evaluations.runner all

# ---------------------------------------------------------------- AWS (never runs automatically)
.PHONY: tf-init
tf-init: ## terraform init (no resources are created)
	terraform -chdir=$(TF_DIR) init

.PHONY: tf-plan
tf-plan: ## terraform plan (read-only; requires AWS credentials)
	terraform -chdir=$(TF_DIR) plan -out=tfplan

.PHONY: tf-apply
tf-apply: ## Apply the saved plan. Creates billable resources: requires CONFIRM=yes
	@test "$(CONFIRM)" = "yes" || (echo "Refusing: this creates billable AWS resources. Re-run with CONFIRM=yes"; exit 1)
	terraform -chdir=$(TF_DIR) apply tfplan

.PHONY: tf-destroy
tf-destroy: ## Destroy all AWS resources created by Terraform: requires CONFIRM=yes
	@test "$(CONFIRM)" = "yes" || (echo "Refusing without CONFIRM=yes"; exit 1)
	terraform -chdir=$(TF_DIR) destroy

.PHONY: aws-preflight
aws-preflight: ## Read-only checks of the deployed AWS resources and guardrails
	EXECUTION_MODE=aws $(PY) python scripts/aws_preflight.py

.PHONY: aws-upload
aws-upload: ## Upload Spark code + curated data to S3 (writes to your bucket): requires CONFIRM=yes
	@test "$(CONFIRM)" = "yes" || (echo "Refusing without CONFIRM=yes"; exit 1)
	@test -n "$(AWS_S3_BUCKET)" || (echo "Set AWS_S3_BUCKET"; exit 1)
	rm -f spark_jobs.zip && zip -qr spark_jobs.zip spark_jobs -x '*/__pycache__/*'
	aws s3 cp spark_jobs/main.py s3://$(AWS_S3_BUCKET)/code/main.py
	aws s3 cp spark_jobs.zip s3://$(AWS_S3_BUCKET)/code/spark_jobs.zip
	aws s3 sync data/raw s3://$(AWS_S3_BUCKET)/raw --exclude '*' --include '*.csv'
	aws s3 sync data/curated s3://$(AWS_S3_BUCKET)/curated --exclude '*' --include '*.parquet'

.PHONY: clean
clean: ## Remove generated data and caches
	rm -rf data .pytest_cache .ruff_cache spark_jobs.zip frontend/.next
