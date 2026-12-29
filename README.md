# secure-landing-zone

An **AWS landing zone** for Kubernetes workloads, with a **secure software supply chain** and an **AI cost-anomaly bot**. Modules are Terraform, environments are **Terragrunt** (dev, staging, prod), and CI holds **no stored cloud keys**.

```
 GitHub Actions ──OIDC token──► AWS STS ──► short-lived role
   │  PR:   fmt, validate, tflint, checkov, plan dev+staging+prod (read-only role) ──► plans posted on the PR
   │  main: apply dev  │  manual: apply staging / prod (prod needs a reviewer)
   │
   │  image: build ─► Trivy scan ─► push ghcr.io ─► SBOM ─► cosign keyless sign ─► SLSA provenance
   ▼
 ┌──────────────── AWS account ───────────────────────────────────────────────┐
 │ VPC (3 AZs, private subnets, flow logs)                                     │
 │   EKS 1.31  ─ KMS-encrypted secrets, audit logs, IMDSv2, API locked to your IP │
 │     ├─ system node group (Graviton) running Karpenter                         │
 │     ├─ Karpenter: spot-first, right-sized nodes, consolidation, CPU cap       │
 │     └─ Kyverno: only admits images signed by this repo's workflow             │
 │ Budget alerts (50% / 80% / forecast 100%)                                     │
 │ Cost bot: EventBridge daily ─► Lambda ─► Cost Explorer ─► anomaly stats       │
 │           ─► Claude explains likely cause + what to check ─► Slack            │
 └───────────────────────────────────────────────────────────────────────────────┘
```

## What this demonstrates

| Area | How |
|---|---|
| Keyless CI/CD | GitHub OIDC; the plan role trusts only `pull_request`, the apply role trusts only jobs in the `dev` / `staging` / `prod` GitHub environments ([module](modules/github-oidc/main.tf)) |
| Environments (Terragrunt) | `live/<env>/<region>/<unit>`: one root config generates backend + provider for every unit, `_envcommon` keeps units identical across envs, `dependency` blocks order cluster → karpenter ([layout](#terragrunt-layout)) |
| State safety | Versioned, KMS-encrypted, TLS-only S3 bucket with native S3 locking (Terraform 1.10+, no DynamoDB) |
| Kubernetes on AWS | `terraform-aws-modules` VPC + EKS + Karpenter, EKS access entries, Pod Identity |
| Cost control | Karpenter spot + Graviton + consolidation + hard CPU limit, single NAT option, AWS Budgets |
| Supply chain (SLSA) | Trivy scan, SPDX SBOM, Sigstore keyless signatures, GitHub build-provenance attestations, Kyverno 1.20 `ImageValidatingPolicy` admission check (fails closed) |
| Policy as code | checkov + tflint in CI; Terraform variable validation blocks an API open to `0.0.0.0/0` |
| FinOps + AI | Statistical anomaly detection (z-score plus a minimum dollar change), with Claude writing the explanation, not doing the detection ([cost-bot](cost-bot/)) |

## Cost warning

Each environment creates real, billable resources. dev and staging cost about **$73/month** for the EKS control plane plus about **$33/month** for one NAT gateway, plus nodes. prod runs three NAT gateways (about $100/month). The cost bot's KMS key adds about $1/month per environment. Apply only what you need, usually just dev. The budget module emails you before surprises. Run `make destroy ENV=dev` when you're done. Everything except `apply` (tests, `validate`, CI static checks) is free.

## Quick start

```bash
make console                                # web console on http://localhost:8090 (sample cost data, no AWS)
make test                                   # cost-bot + console generator unit tests
make validate                               # terragrunt validate, every unit in every env, no AWS needed
make graph ENV=dev                          # show unit order: cluster -> karpenter, budget, cost-bot

# One-time, with your own AWS admin credentials:
make bootstrap REPO=prashi23/secure-landing-zone   # or your fork
#  then in GitHub, repo variables: AWS_PLAN_ROLE_ARN, AWS_APPLY_ROLE_ARN, TF_STATE_BUCKET,
#  API_ALLOWED_CIDRS (your IP/32), ALERT_EMAILS; environments dev, staging, prod
#  (add required reviewers and a main-only branch rule to staging and prod).

export TF_STATE_BUCKET=<bootstrap output> API_ALLOWED_CIDRS=<your-ip>/32 ALERT_EMAILS=you@example.com
make plan ENV=dev
make apply ENV=dev && make karpenter-apply ENV=dev
```

**Does it work?** See [a real run](docs/proof-run.md) of signature checks and admission, or start the `verify` workflow yourself.

## Console

![Console](docs/screenshot.png)

A static page that shows the environments, the cost bot's anomaly checks, the image pipeline and the guardrails. `console/generate.py` builds `data.json` from the repo itself: it parses `live/*/env.hcl` and the workflows, and runs the cost bot's real `detect()` and `explain()` over the synthetic sample in `console/sample/costs.json`. The explanations are recorded demo text, labelled as such.

```bash
make console-dist        # writes console/dist/ (index.html, styles.css, app.js, data.json); relative paths, works under any subpath
make console-data LIVE=1 # use real Cost Explorer data instead (needs AWS credentials; explanations fall back to raw numbers)
```

`console/dist/` is not committed; rebuild it with `make console-dist`.

## Terragrunt layout

```
live/
├── root.hcl                  generates backend.tf (S3, native locking) + provider.tf for every unit
├── _envcommon/               one file per unit type: module source + inputs taken from env.hcl
│   ├── cluster.hcl  karpenter.hcl  budget.hcl  cost-bot.hcl
├── dev/      env.hcl         single NAT, $150 budget, 10.40.0.0/16   (auto-applied from main)
├── staging/  env.hcl         single NAT, $200 budget, 10.41.0.0/16   (manual apply)
└── prod/     env.hcl         NAT per AZ, $400 budget, 10.42.0.0/16   (manual apply, reviewer required)
    └── us-east-1/region.hcl
        ├── cluster/terragrunt.hcl     VPC + EKS + Karpenter IAM and interruption queue
        ├── karpenter/terragrunt.hcl   Helm release; depends on cluster (mock outputs for validate/plan)
        ├── budget/terragrunt.hcl
        └── cost-bot/terragrunt.hcl
```

Settings layer from general to specific: `root.hcl` → `env.hcl` → `region.hcl` → the unit. A unit's `terragrunt.hcl` is just two `include` blocks, so environments differ only where `env.hcl` says they do. `bootstrap/` stays plain Terraform because it creates the state bucket every unit stores its state in.

Adding a region is one folder (`live/prod/eu-west-1/` with its own `region.hcl`). Moving prod to its own AWS account means setting `SLZ_PROD_ACCOUNT_ID` (the generated provider then refuses any other account) and running `bootstrap/` in that account.

Put the cost bot's secrets in Secrets Manager yourself (never in Terraform state):

```bash
aws secretsmanager put-secret-value --secret-id slz-dev/cost-bot \
  --secret-string '{"anthropic_api_key":"...","slack_webhook_url":"..."}'
```

## Design notes

- **Detection is math, the LLM only explains.** Anomalies are found with a trailing-mean z-score plus a minimum dollar change, which is cheap, deterministic and unit-tested. Claude turns the numbers into "EC2 is up $32/day (~$960/month); likely a new node group or spot fallback to on-demand; check: Cost Explorer → EC2 → group by usage type". If the API fails, the bot still posts the raw numbers.
- **The apply role is admin on purpose for v1**, but you can only reach it through a reviewed GitHub environment. The next step is a custom least-privilege policy generated from CloudTrail (IAM Access Analyzer).

## Roadmap

- [ ] Least-privilege apply role from IAM Access Analyzer policy generation
- [ ] AWS Organizations + SCPs, one account per environment (the Terragrunt layout already supports it)
- [ ] GuardDuty + Security Hub + CloudTrail org trail
- [ ] Exclude the karpenter unit from PR plans until its cluster exists (Helm needs a live API)
- [ ] Argo CD on the cluster, syncing the paved-road-ai platform

## License

MIT
