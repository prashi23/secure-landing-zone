"""Build console/dist/data.json from this repo's own files and the cost bot's own code.

Nothing here is hand-copied: environments come from live/*/env.hcl, the apply rules from
.github/workflows/terraform.yaml, the image pipeline from .github/workflows/image.yaml, the
admission rule from k8s/policies/verify-images.yaml, and anomalies from cost_bot.anomaly.detect
run over console/sample/costs.json. If a file stops saying what the console claims, generation
fails instead of showing something stale.

    uv run --project cost-bot python console/generate.py            # sample data
    uv run --project cost-bot python console/generate.py --live     # real Cost Explorer (needs AWS creds)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cost_bot.anomaly import detect, parse_cost_explorer
from cost_bot.explain import MODEL, explain

REPO = Path(__file__).resolve().parent.parent
SAMPLE_DIR = REPO / "console" / "sample"
LOOKBACK_DAYS = 14  # same default as cost_bot.handler.run and the Lambda's LOOKBACK_DAYS
MIN_DELTA_USD = 5.0
SCHEMA_VERSION = 1


class GenerationError(RuntimeError):
    pass


def _read(rel: str) -> str:
    return (REPO / rel).read_text()


def _search(pattern: str, text: str, where: str, flags: int = re.M) -> re.Match:
    m = re.search(pattern, text, flags)
    if not m:
        raise GenerationError(f"{where}: expected to match {pattern!r}")
    return m


def _hcl_value(raw: str) -> Any:
    raw = raw.strip()
    if raw in ("true", "false"):
        return raw == "true"
    if raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1]
    if re.fullmatch(r"-?\d+(\.\d+)?", raw):
        return float(raw) if "." in raw else int(raw)
    return raw


# --- Environments ---------------------------------------------------------------------------

ENV_KEYS = ("env", "vpc_cidr", "kubernetes_version", "single_nat_gateway", "monthly_budget_usd")


def parse_env_hcl(text: str, where: str = "env.hcl") -> dict[str, Any]:
    """Read the known locals from an env.hcl. Simple on purpose: these files are flat key = value."""
    out: dict[str, Any] = {}
    for key in ENV_KEYS:
        m = _search(rf"^\s*{key}\s*=\s*(.+?)\s*$", text, where)
        out[key] = _hcl_value(m.group(1))
    acct = _search(r'^\s*account_id\s*=\s*get_env\("([A-Z0-9_]+)"', text, where)
    out["account_id_env"] = acct.group(1)
    first_comment = re.match(r"\s*#\s*(.+)", text)
    out["summary"] = first_comment.group(1).strip() if first_comment else ""
    return out


def parse_dependencies(text: str) -> list[str]:
    """Unit names this _envcommon file depends on, from `dependency` blocks' config_path."""
    return re.findall(r'config_path\s*=\s*"[^"]*/\.\./([\w-]+)"', text)


def unit_order(deps: dict[str, list[str]]) -> list[list[str]]:
    """Group units into waves: each wave only depends on earlier waves (what run --all does)."""
    remaining = dict(deps)
    done: set[str] = set()
    waves = []
    while remaining:
        wave = sorted(u for u, d in remaining.items() if set(d) <= done)
        if not wave:
            raise GenerationError(f"dependency cycle in units: {remaining}")
        waves.append(wave)
        done.update(wave)
        for u in wave:
            del remaining[u]
    return waves


def parse_apply_rules(workflow: str) -> dict[str, dict[str, Any]]:
    """How each environment gets applied, read from .github/workflows/terraform.yaml."""
    where = ".github/workflows/terraform.yaml"
    _search(r"^  push:\n    branches: \[main\]", workflow, where)
    push_env = _search(r"github\.event_name == 'push' && '([\w-]+)'", workflow, where).group(1)
    dispatch = _search(r"^  workflow_dispatch:(?:\n {4,}.*)*?\n {8}options: \[([^\]]+)\]", workflow, where)
    manual_envs = [e.strip() for e in dispatch.group(1).split(",")]
    _search(r"^    environment: \$\{\{.*\}\}", workflow, where)  # apply job runs in a GitHub environment
    reviewed = re.findall(r"the ([\w-]+) environment requires a reviewer", workflow)
    rules = {push_env: {"trigger": "merge to main", "manual": False, "reviewer": push_env in reviewed}}
    for env in manual_envs:
        rules[env] = {"trigger": "Run workflow (workflow_dispatch)", "manual": True,
                      "reviewer": env in reviewed}
    return rules


def build_environments() -> dict[str, Any]:
    rules = parse_apply_rules(_read(".github/workflows/terraform.yaml"))
    envs = []
    for env_dir in sorted((REPO / "live").glob("*/env.hcl"), key=lambda p: ["dev", "staging", "prod"].index(
            p.parent.name) if p.parent.name in ("dev", "staging", "prod") else 99):
        name = env_dir.parent.name
        cfg = parse_env_hcl(env_dir.read_text(), str(env_dir.relative_to(REPO)))
        if cfg["env"] != name:
            raise GenerationError(f"{env_dir}: env = {cfg['env']!r} but folder is {name!r}")
        regions = []
        for region_hcl in sorted(env_dir.parent.glob("*/region.hcl")):
            region = _search(r'region\s*=\s*"([\w-]+)"', region_hcl.read_text(), str(region_hcl)).group(1)
            units = sorted(p.parent.name for p in region_hcl.parent.glob("*/terragrunt.hcl"))
            regions.append({"region": region, "units": units})
        rule = rules.get(name)
        if rule is None:
            raise GenerationError(f"no apply rule for {name} in terraform.yaml")
        envs.append({
            "name": name,
            "summary": cfg["summary"],
            "vpc_cidr": cfg["vpc_cidr"],
            "nat": "single" if cfg["single_nat_gateway"] else "per-az",
            "kubernetes_version": str(cfg["kubernetes_version"]),
            "monthly_budget_usd": cfg["monthly_budget_usd"],
            "account_id": f"set via {cfg['account_id_env']}",
            "regions": regions,
            "apply": rule,
            "source": str(env_dir.relative_to(REPO)),
        })
    units = sorted({u for e in envs for r in e["regions"] for u in r["units"]})
    deps = {}
    for u in units:
        common = REPO / "live" / "_envcommon" / f"{u}.hcl"
        deps[u] = parse_dependencies(common.read_text()) if common.exists() else []
    return {
        "environments": envs,
        "units": [{"name": u, "depends_on": deps[u]} for u in units],
        "unit_waves": unit_order(deps),
    }


# --- Cost anomalies -------------------------------------------------------------------------


class RecordedClient:
    """Stands in for anthropic.Anthropic: returns a recorded explanation, records the call."""

    def __init__(self, text: str):
        self.text = text
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=self)

    def create(self, **kw: Any) -> SimpleNamespace:
        self.calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=self.text)])


class DownClient:
    """Simulates the API failing, so explain() takes its fallback path."""

    def __init__(self) -> None:
        self.beta = SimpleNamespace(messages=self)

    def create(self, **kw: Any) -> None:
        raise ConnectionError("simulated: Claude API unreachable")


def replay(results_by_time: list[dict], explanations: dict[str, str] | None,
           lookback_days: int = LOOKBACK_DAYS) -> dict[str, Any]:
    """Run the bot's detection the way the daily Lambda would, once per day in the dataset."""
    dates = [r["TimePeriod"]["Start"] for r in results_by_time]
    series = parse_cost_explorer(results_by_time)
    runs = []
    for i in range(lookback_days, len(dates)):
        window = {svc: costs[i - lookback_days:i + 1] for svc, costs in series.items()}
        found = detect(window, min_delta_usd=MIN_DELTA_USD)
        if not found:
            continue
        day = dates[i]
        if explanations is not None:
            if day not in explanations:
                raise GenerationError(f"no recorded explanation for anomaly day {day}")
            client = RecordedClient(explanations[day])
            message = explain(client, found)
            if not client.calls:
                raise GenerationError("explain() did not call the client")
            label = "Recorded explanation (demo)"
        else:
            message = explain(DownClient(), found)
            label = "Raw numbers (no explanation generated in live mode)"
        runs.append({
            "date": day,
            "anomalies": [{
                "service": a.service, "cost": a.yesterday, "baseline_mean": a.baseline_mean,
                "baseline_std": a.baseline_std, "delta": a.delta,
                # JSON has no infinity: a flat non-zero baseline gives z = inf in detect().
                "z": a.z if a.z is not None and math.isfinite(a.z) else None,
                "z_kind": "new spend" if a.z is None else ("flat baseline" if math.isinf(a.z) else "z"),
                "pct_increase": None if a.pct_increase is None else round(a.pct_increase, 1),
            } for a in found],
            "explanation": {"label": label, "text": message},
            "fallback": {"label": "If the Claude API fails", "text": explain(DownClient(), found)},
        })
    services = sorted(series, key=lambda s: sum(series[s]), reverse=True)
    return {
        "dates": dates,
        "services": [{"name": s, "daily": [round(c, 2) for c in series[s]], "total": round(sum(series[s]), 2)}
                     for s in services],
        "lookback_days": lookback_days,
        "first_checked_date": dates[lookback_days] if len(dates) > lookback_days else None,
        "z_threshold": 3.0,
        "min_delta_usd": MIN_DELTA_USD,
        "runs": runs,
        "model": MODEL,
    }


def load_sample() -> tuple[list[dict], dict[str, str]]:
    costs = json.loads((SAMPLE_DIR / "costs.json").read_text())
    explanations = json.loads((SAMPLE_DIR / "explanations.json").read_text())
    explanations.pop("_note", None)
    return costs["ResultsByTime"], explanations


def load_live(days: int = 45) -> list[dict]:  # pragma: no cover - needs AWS credentials
    import boto3

    today = date.today()
    resp = boto3.client("ce", region_name="us-east-1").get_cost_and_usage(
        TimePeriod={"Start": (today - timedelta(days=days)).isoformat(), "End": today.isoformat()},
        Granularity="DAILY", Metrics=["UnblendedCost"], GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
    )
    return resp["ResultsByTime"]


# --- Supply chain ---------------------------------------------------------------------------

def _short_ref(uses: str) -> str:
    """owner/action@<40-hex sha> # v1.2.3  ->  owner/action@v1.2.3 · pinned"""
    m = re.match(r"^([\w./-]+)@[0-9a-f]{40}\s*#\s*(\S+)", uses)
    return f"{m.group(1)}@{m.group(2)} · pinned" if m else uses


STAGES = [  # (stage id, how to recognise the step in image.yaml)
    ("build", r"docker/build-push-action"),
    ("scan", r"aquasecurity/trivy-action"),
    ("sbom", r"anchore/sbom-action"),
    ("sign", r"cosign sign "),
    ("sbom-attest", r"cosign attest "),
    ("provenance", r"actions/attest-build-provenance"),
]


def parse_steps(workflow: str) -> list[dict[str, str]]:
    """Split the build job's steps (6-space `- ` items) into name / uses / if / run."""
    steps_block = _search(r"^    steps:\n((?:      .*\n?|\n)+)", workflow, "image.yaml").group(1)
    steps = []
    for chunk in re.split(r"^      - ", steps_block, flags=re.M)[1:]:
        chunk = "      " + chunk
        step = {}
        for key in ("name", "uses", "if"):
            m = re.search(rf"^ {{6,8}}{key}: (.+)$", chunk, re.M)
            if m:
                step[key] = m.group(1).strip()
        m = re.search(r"^ {8}run: (.+)$", chunk, re.M)
        if m:
            step["run"] = m.group(1).strip()
        steps.append(step)
    return steps


def build_supply_chain() -> dict[str, Any]:
    workflow = _read(".github/workflows/image.yaml")
    steps = parse_steps(workflow)
    pipeline = []
    for stage, pattern in STAGES:
        matches = [s for s in steps if re.search(pattern, s.get("uses", "") + " " + s.get("run", ""))]
        if not matches:
            raise GenerationError(f"image.yaml: no step for stage {stage!r} ({pattern})")
        s = matches[0]
        main_only = s.get("if", "").strip() == "github.event_name == 'push'"
        pipeline.append({
            "stage": stage,
            "name": s.get("name") or s["uses"],
            "uses": _short_ref(s.get("uses", "")),
            "run": s.get("run", ""),
            "runs_on": "main only" if main_only else "pull requests and main",
        })
    order = [p["stage"] for p in pipeline]
    text_of = [s.get("uses", "") + " " + s.get("run", "") for s in steps]
    indices = [next(i for i, t in enumerate(text_of) if re.search(pat, t)) for _, pat in STAGES]
    if indices != sorted(indices):
        raise GenerationError(f"image.yaml step order changed: {order}")
    build = next(s for s in steps if "docker/build-push-action" in s.get("uses", ""))
    pushes_in_build = "push: ${{ github.event_name == 'push' }}" in workflow

    policy = _read("k8s/policies/verify-images.yaml")
    where = "k8s/policies/verify-images.yaml"
    kyverno = {
        "kind": _search(r"^kind: (\w+)", policy, where).group(1),
        "policy": _search(r"^  name: ([\w-]+)", policy, where).group(1),
        "action": _search(r"validationActions: \[(\w+)\]", policy, where).group(1),
        "failure_policy": _search(r"failurePolicy: (\w+)", policy, where).group(1),
        "namespace_label": "{}: {}".format(
            *_search(r"matchLabels:\n\s+([\w-]+): ([\w-]+)", policy, where).groups()),
        "images": _search(r'matchImageReferences:\n\s+- glob: "([^"]+)"', policy, where).group(1),
        "issuer": _search(r"issuer: (\S+)", policy, where).group(1),
        "subject": _search(r'subject: "([^"]+)"', policy, where).group(1),
        "rekor": _search(r"ctlog:\n\s+url: (\S+)", policy, where).group(1),
        "attestation_type": _search(r"type: (https://slsa\.dev/\S+)", policy, where).group(1),
        "build_type": _search(r"buildType == '(https://actions\.github\.io/[^']+)'", policy, where).group(1),
        "mutate_digest": "mutateDigest: true" in policy,
        "source": where,
    }
    return {
        "workflow": ".github/workflows/image.yaml",
        "pipeline": pipeline,
        "push_in_build_step": pushes_in_build,
        "build_step": build.get("name", ""),
        "kyverno": kyverno,
    }


# --- Guardrails -----------------------------------------------------------------------------

GUARDRAILS = [
    ("Kubernetes API never open to the internet",
     "Terraform validation fails if api_allowed_cidrs contains 0.0.0.0/0.",
     "modules/cluster/variables.tf", r'condition\s*=\s*!contains\(var\.api_allowed_cidrs, "0\.0\.0\.0/0"\)'),
    ("Plan role: pull requests only",
     "The plan role (ReadOnlyAccess plus the state bucket) only trusts OIDC tokens from pull requests.",
     "modules/github-oidc/main.tf", r'plan\s*=\s*\["repo:\$\{var\.github_repo\}:pull_request"\]'),
    ("Apply role: GitHub environments only",
     "The apply role trusts only jobs running in the dev, staging or prod GitHub environment.",
     "modules/github-oidc/main.tf",
     r'apply\s*=\s*\[for env in var\.environments : "repo:\$\{var\.github_repo\}:environment:\$\{env\}"\]'),
    ("State bucket refuses plain HTTP",
     "Bucket policy denies every S3 action when aws:SecureTransport is false.",
     "bootstrap/main.tf", r'Condition = \{ Bool = \{ "aws:SecureTransport" = "false" \} \}'),
    ("State encrypted with KMS",
     "Server-side encryption defaults to aws:kms with a bucket key.",
     "bootstrap/main.tf", r'sse_algorithm = "aws:kms"'),
    ("State versioned",
     "Every state write keeps the previous version, so a bad apply can be rolled back.",
     "bootstrap/main.tf", r'versioning_configuration \{ status = "Enabled" \}'),
    ("tflint on every pull request",
     "Lints all modules in the static job.",
     ".github/workflows/terraform.yaml", r"run: tflint --recursive --chdir modules"),
    ("checkov blocks the build",
     "IaC scan of Terraform, Kubernetes, GitHub Actions and Dockerfile; soft_fail is off.",
     ".github/workflows/terraform.yaml", r"soft_fail: false"),
]


def build_guardrails() -> list[dict[str, str]]:
    out = []
    for title, detail, path, pattern in GUARDRAILS:
        text = _read(path)
        m = _search(pattern, text, path)
        line_no = text.count("\n", 0, m.start()) + 1
        line = text.splitlines()[line_no - 1].strip()
        out.append({"title": title, "detail": detail, "source": f"{path}:{line_no}", "evidence": line})
    return out


# --- Assemble -------------------------------------------------------------------------------


def git_commit() -> str:
    try:
        sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"],
                               capture_output=True, text=True, check=True).stdout.strip()
        return sha + ("+local changes" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build(live: bool = False) -> dict[str, Any]:
    if live:
        results, explanations, source = load_live(), None, "live"
    else:
        (results, explanations), source = load_sample(), "sample"
    infra = build_environments()
    return {
        "schema_version": SCHEMA_VERSION,
        "project": "secure-landing-zone",
        "tagline": "AWS landing zone for Kubernetes: keyless CI, signed images, cost-anomaly bot.",
        "data_source": source,
        "commit": git_commit(),
        **infra,
        "costs": replay(results, explanations) | {
            "source_file": "console/sample/costs.json" if source == "sample" else "AWS Cost Explorer",
            "fallback_note": "explain() returns fallback_text() when the API call raises or the model "
                             "refuses, so the alert still goes out with the raw numbers.",
        },
        "supply_chain": build_supply_chain(),
        "guardrails": build_guardrails(),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=REPO / "console" / "dist" / "data.json")
    p.add_argument("--live", action="store_true",
                   help="read real Cost Explorer data (uses your AWS credentials)")
    args = p.parse_args()
    data = build(live=args.live)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1, allow_nan=False) + "\n")
    n = sum(len(r["anomalies"]) for r in data["costs"]["runs"])
    print(f"wrote {args.out.relative_to(REPO) if args.out.is_relative_to(REPO) else args.out}: "
          f"{len(data['environments'])} environments, {n} anomalies ({data['data_source']} data)")


if __name__ == "__main__":
    main()
