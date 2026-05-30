.PHONY: help install setup-env provision provision-no-wait-rds teardown state smoke init-db upload-docs ingest run-local deploy upload-frontend test cleanup all

PY     ?= python3.11
VENV   := .venv
ACT    := . $(VENV)/bin/activate &&
ENVFILE := .env

# load .env into make's environment (export each line that's not a comment)
ifneq (,$(wildcard $(ENVFILE)))
include $(ENVFILE)
export
endif

help:                ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

install:             ## Create venv + install Python deps
	$(PY) -m venv $(VENV)
	$(ACT) pip install --upgrade pip
	$(ACT) pip install -r requirements.txt
	@echo "✅  venv ready. Activate with:  source $(VENV)/bin/activate"

setup-env:           ## Interactive .env builder
	./scripts/setup-env.sh

provision:           ## Provision all AWS infra (prompts for keys). State → infra/state.json
	./scripts/provision-aws.sh

provision-no-wait-rds: ## Same as provision, but don't block on RDS startup
	./scripts/provision-aws.sh --no-wait-for-rds

teardown:            ## Tear down everything in infra/state.json (typed 'delete' to confirm)
	./scripts/teardown-aws.sh

state:               ## Pretty-print infra/state.json (password redacted)
	@test -f infra/state.json || (echo "no state file — run 'make provision'"; exit 1)
	@$(PY) -c "import json,sys; s=json.load(open('infra/state.json')); s['db_password']='***REDACTED***' if s.get('db_password') else None; print(json.dumps(s, indent=2, sort_keys=True))"

smoke:               ## Smoke-test Bedrock + RDS + DynamoDB + S3
	$(ACT) ./scripts/smoke-test.sh

init-db:             ## Apply infra/schema.sql against RDS
	./scripts/init-db.sh

upload-docs:         ## Push docs/* to S3 DOCS_BUCKET
	./scripts/upload-docs-to-s3.sh

ingest:              ## Embed all docs and store in pgvector
	$(ACT) ./scripts/ingest.sh

run-local:           ## Start uvicorn on http://localhost:$(API_PORT)
	$(ACT) ./scripts/run-local.sh

deploy:              ## Rsync backend/ to EC2 and restart systemd unit
	./scripts/deploy-to-ec2.sh

upload-frontend:     ## Push frontend/index.html to S3 WEB_BUCKET. Pass API=http://...
	./scripts/upload-frontend-to-s3.sh "$(API)"

test:                ## Run all pytest suites against a running API on $(API_URL)
	$(ACT) pytest -q tests/

cleanup:             ## Drop the documents table + clear DynamoDB items
	$(ACT) ./scripts/cleanup.sh

all: install init-db upload-docs ingest run-local
