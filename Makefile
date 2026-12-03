ENV ?= dev
ENVS := dev staging prod
UNIT_DIR = live/$(ENV)/us-east-1

.PHONY: help test lint cost-bot-zip fmt validate bootstrap plan apply destroy karpenter-apply graph \
	console-data console-dist console

help:  ## show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

test:  ## cost-bot and console generator unit tests
	cd cost-bot && uv run pytest -q
	uv run --project cost-bot pytest -q console/tests

lint:  ## ruff on the cost bot and the console generator
	cd cost-bot && uv run ruff check .
	uv run --project cost-bot ruff check console

# Static web console. The generator runs the cost bot's own code, so it uses the cost-bot uv project.
CONSOLE_DIST = console/dist
CONSOLE_PORT ?= 8090

console-data:  ## build console/dist/data.json from the repo + sample costs (LIVE=1: real Cost Explorer)
	uv run --project cost-bot python console/generate.py --out $(CONSOLE_DIST)/data.json $(if $(LIVE),--live)

console-dist: console-data  ## build console/dist/ as a self-contained static site (relative paths only)
	cp console/web/index.html console/web/styles.css console/web/app.js $(CONSOLE_DIST)/

console: console-dist  ## build the console and serve it on http://localhost:8090
	@echo "serving $(CONSOLE_DIST) on http://localhost:$(CONSOLE_PORT)/"
	python3 -m http.server $(CONSOLE_PORT) --bind 127.0.0.1 --directory $(CONSOLE_DIST)

cost-bot-zip:  ## package the Lambda (arm64, Python 3.13) into cost-bot/dist/cost-bot.zip
	rm -rf cost-bot/dist && mkdir -p cost-bot/dist/pkg
	cd cost-bot && uv pip install --quiet --target dist/pkg --python-platform aarch64-manylinux2014 \
	  --python-version 3.13 --only-binary=:all: anthropic httpx
	cp -R cost-bot/src/cost_bot cost-bot/dist/pkg/
	cd cost-bot/dist/pkg && zip -qr ../cost-bot.zip .

fmt:  ## format Terraform and Terragrunt files
	terraform fmt -recursive
	terragrunt hcl fmt --working-dir live

# Offline: local backend, and every AWS credential source blanked so nothing can reach AWS.
OFFLINE_ENV = TG_OFFLINE_VALIDATE=true AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null \
  AWS_PROFILE= AWS_ACCESS_KEY_ID= AWS_SECRET_ACCESS_KEY= AWS_SESSION_TOKEN= AWS_EC2_METADATA_DISABLED=true

validate: cost-bot-zip  ## validate every unit in every environment, without touching AWS
	@for env in $(ENVS); do \
	  echo "== $$env"; \
	  $(OFFLINE_ENV) terragrunt run --all --non-interactive --working-dir live/$$env \
	    -- init -input=false >/dev/null || exit 1; \
	  $(OFFLINE_ENV) terragrunt run --all --non-interactive --working-dir live/$$env -- validate || exit 1; \
	done

graph:  ## show the unit dependency order for ENV
	terragrunt dag graph --working-dir live/$(ENV)

bootstrap:  ## one-time: state bucket + GitHub OIDC roles (uses your own AWS credentials)
	@test -n "$(REPO)" || (echo "usage: make bootstrap REPO=your-user/secure-landing-zone" && exit 1)
	terraform -chdir=bootstrap init && terraform -chdir=bootstrap apply -var github_repo=$(REPO)

plan: cost-bot-zip  ## plan every unit in ENV (needs TF_STATE_BUCKET, API_ALLOWED_CIDRS, ALERT_EMAILS)
	terragrunt run --all --working-dir live/$(ENV) -- plan

apply: cost-bot-zip  ## apply ENV. Costs money: dev ~$110/month + nodes, prod more (3 NAT gateways)
	terragrunt run --all --working-dir live/$(ENV) -- apply

karpenter-apply:  ## install the Karpenter NodePool for ENV (after apply + kubeconfig)
	cluster=$$(terragrunt output -raw cluster_name --working-dir $(UNIT_DIR)/cluster); \
	node_role=$$(terragrunt output -raw karpenter_node_role_name --working-dir $(UNIT_DIR)/cluster); \
	sed -e "s/CLUSTER_NAME/$$cluster/g" -e "s/KARPENTER_NODE_ROLE/$$node_role/g" k8s/karpenter/nodepool.yaml | kubectl apply -f -

destroy:  ## destroy every unit in ENV (karpenter first, cluster last)
	terragrunt run --all --working-dir live/$(ENV) -- destroy
