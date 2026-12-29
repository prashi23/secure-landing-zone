# A real run

From [this GitHub Actions run](https://github.com/prashi23/secure-landing-zone/actions/runs/52542265855) on 2026-12-29, on a kind cluster with Kyverno 1.20 and [`k8s/policies/verify-images.yaml`](../k8s/policies/verify-images.yaml).

**`cosign verify` on the published image:**

```
  - The cosign claims were validated
  - Existence of the claims in the transparency log was verified offline
  - The code-signing certificate was verified using trusted certificate authority certificates
```

**Kyverno admits the signed image and pins it to its digest:**

```
pod/signed created
ghcr.io/prashi23/sample-app:f7c6d59a16c6225089c7f12463da5810042f1f23@sha256:252571e5e01d2377969f8ae913bcb0e34b14b5e1acfa21b31cd3f4e6eaeb8fdb
```

**Kyverno rejects an unsigned one.** The image is real: an earlier build pushed it, then failed its vulnerability scan before the signing step.

```
Error from server: admission webhook "ivpol.validate.kyverno.svc-fail-finegrained-verify-signed-images" denied the request: Policy verify-signed-images failed: Image is not signed by this repo's image workflow on main.; verification details: image "ghcr.io/prashi23/sample-app:3d6ef2b47b4c24456f9c634fe431ebf5bb4f9015@sha256:812bb51fcaf176976ee00ac7fa228cf7253181caed248922ade1de90b7df37c7", attestor "releaseWorkflow": failed to verify cosign signatures: no signatures found
```

What it does not show: this ran on kind, not EKS. The Terraform is validated in CI, but this run does not apply it to AWS.
