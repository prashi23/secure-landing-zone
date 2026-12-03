.PHONY: help test cost-bot-zip fmt validate bootstrap plan apply destroy karpenter-apply

help:  ## show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

test:  ## cost-bot unit tests
	cd cost-bot && uv run pytest -q

cost-bot-zip:  ## package the Lambda (arm64, Python 3.13) into cost-bot/dist/cost-bot.zip
	rm -rf cost-bot/dist && mkdir -p cost-bot/dist/pkg
	cd cost-bot && uv pip install --quiet --target dist/pkg --python-platform aarch64-manylinux2014 \
	  --python-version 3.13 --only-binary=:all: anthropic httpx
	cp -R cost-bot/src/cost_bot cost-bot/dist/pkg/
	cd cost-bot/dist/pkg && zip -qr ../cost-bot.zip .

fmt:  ## terraform fmt
	terraform fmt -recursive

validate: cost-bot-zip  ## terraform validate without touching AWS
	for d in bootstrap envs/dev; do terraform -chdir=$$d init -backend=false -input=false >/dev/null && terraform -chdir=$$d validate; done

bootstrap:  ## one-time: state bucket + GitHub OIDC roles (uses your own AWS credentials)
	@test -n "$(REPO)" || (echo "usage: make bootstrap REPO=your-user/secure-landing-zone" && exit 1)
	terraform -chdir=bootstrap init && terraform -chdir=bootstrap apply -var github_repo=$(REPO)

plan: cost-bot-zip  ## plan envs/dev locally (STATE_BUCKET=... from bootstrap output)
	terraform -chdir=envs/dev init -backend-config="bucket=$(STATE_BUCKET)" && terraform -chdir=envs/dev plan

apply: cost-bot-zip  ## apply envs/dev locally. Costs money: about $110/month + nodes
	terraform -chdir=envs/dev apply

karpenter-apply:  ## install the Karpenter NodePool (after apply + kubeconfig)
	cluster=$$(terraform -chdir=envs/dev output -raw cluster_name); \
	node_role=$$(terraform -chdir=envs/dev output -raw karpenter_node_role); \
	sed -e "s/CLUSTER_NAME/$$cluster/g" -e "s/KARPENTER_NODE_ROLE/$$node_role/g" k8s/karpenter/nodepool.yaml | kubectl apply -f -

destroy:  ## tear everything in envs/dev down
	terraform -chdir=envs/dev destroy
