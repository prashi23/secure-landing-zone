# secure-landing-zone

A production-style **AWS landing zone** for Kubernetes workloads, with a **secure software supply chain** and an **AI cost-anomaly bot**. Everything is Terraform; CI holds **no stored cloud keys**.

```
 GitHub Actions ──OIDC token──► AWS STS ──► short-lived role
   │  PR:   fmt, validate, tflint, checkov, plan (read-only role) ──► plan posted on the PR
   │  main: apply (admin role, only via protected "production" environment)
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
| Keyless CI/CD | GitHub OIDC; the plan role trusts only `pull_request`, the apply role trusts only the `production` environment ([module](modules/github-oidc/main.tf)) |
| State safety | Versioned, KMS-encrypted, TLS-only S3 bucket with native S3 locking (Terraform 1.10+, no DynamoDB) |
| Kubernetes on AWS | `terraform-aws-modules` VPC + EKS + Karpenter, EKS access entries, Pod Identity |
| Cost control | Karpenter spot + Graviton + consolidation + hard CPU limit, single NAT option, AWS Budgets |
| Supply chain (SLSA) | Trivy scan, SPDX SBOM, Sigstore keyless signatures, GitHub build-provenance attestations, Kyverno `verifyImages` admission check |
| Policy as code | checkov + tflint in CI; Terraform variable validation blocks an API open to `0.0.0.0/0` |
| FinOps + AI | Statistical anomaly detection (z-score plus a minimum dollar change), with Claude writing the explanation, not doing the detection ([cost-bot](cost-bot/)) |

## Cost warning

`envs/dev` creates real, billable resources: about **$73/month** for the EKS control plane and about **$33/month** for one NAT gateway, plus nodes. The budget module emails you before surprises. Run `make destroy` when you're done. Everything except `apply` (tests, `validate`, CI static checks) is free.

## Quick start

```bash
make test                                   # cost-bot unit tests
make validate                               # terraform validate, no AWS needed

# One-time, with your own AWS admin credentials:
make bootstrap REPO=<your-github-user>/secure-landing-zone
#  then in GitHub: repo variables AWS_PLAN_ROLE_ARN, TF_STATE_BUCKET, API_ALLOWED_CIDRS, ALERT_EMAILS;
#  environment "production" with required reviewers and variable AWS_APPLY_ROLE_ARN.

cp envs/dev/terraform.tfvars.example envs/dev/terraform.tfvars   # fill in
make plan STATE_BUCKET=<bootstrap output>
make apply && make karpenter-apply
```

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
- [ ] AWS Organizations + SCPs (multi-account: security, log-archive, workloads)
- [ ] GuardDuty + Security Hub + CloudTrail org trail
- [ ] Argo CD on the cluster, syncing the paved-road-ai platform

## License

MIT
