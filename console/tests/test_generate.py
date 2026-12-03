import json
import re
from pathlib import Path

import pytest
from cost_bot import anomaly
from cost_bot.explain import MODEL, fallback_text

import generate

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "console" / "web"


@pytest.fixture(scope="module")
def data():
    d = generate.build()
    json.dumps(d, allow_nan=False)  # must be strict JSON (no Infinity / NaN)
    return d


def test_parse_env_hcl_reads_known_keys():
    text = '''# One line summary.
locals {
  env = "qa"
  account_id = get_env("SLZ_QA_ACCOUNT_ID", "")
  vpc_cidr           = "10.9.0.0/16"
  kubernetes_version = "1.32"
  single_nat_gateway = false
  monthly_budget_usd = 75
}
'''
    assert generate.parse_env_hcl(text) == {
        "env": "qa", "vpc_cidr": "10.9.0.0/16", "kubernetes_version": "1.32", "single_nat_gateway": False,
        "monthly_budget_usd": 75, "account_id_env": "SLZ_QA_ACCOUNT_ID", "summary": "One line summary.",
    }


def test_parse_env_hcl_fails_loudly_on_missing_key():
    with pytest.raises(generate.GenerationError):
        generate.parse_env_hcl('locals {\n  env = "x"\n}\n')


@pytest.mark.parametrize("env", ["dev", "staging", "prod"])
def test_environment_matches_env_hcl(data, env):
    text = (REPO / "live" / env / "env.hcl").read_text()
    got = next(e for e in data["environments"] if e["name"] == env)

    def raw(key):
        return re.search(rf"^\s*{key}\s*=\s*(.+)$", text, re.M).group(1).strip().strip('"')

    assert got["vpc_cidr"] == raw("vpc_cidr")
    assert got["kubernetes_version"] == raw("kubernetes_version")
    assert got["monthly_budget_usd"] == int(raw("monthly_budget_usd"))
    assert got["nat"] == ("single" if raw("single_nat_gateway") == "true" else "per-az")
    assert got["account_id"] == f"set via SLZ_{env.upper()}_ACCOUNT_ID"
    units = ["budget", "cluster", "cost-bot", "karpenter"]
    assert got["regions"] == [{"region": "us-east-1", "units": units}]


def test_no_account_ids_in_output(data):
    assert not re.search(r"\b\d{12}\b", json.dumps(data))


def test_apply_rules_come_from_workflow(data):
    rules = {e["name"]: e["apply"] for e in data["environments"]}
    assert rules["dev"] == {"trigger": "merge to main", "manual": False, "reviewer": False}
    assert rules["staging"]["manual"] and not rules["staging"]["reviewer"]
    assert rules["prod"]["manual"] and rules["prod"]["reviewer"]


def test_unit_order_puts_karpenter_after_cluster(data):
    assert data["unit_waves"] == [["budget", "cluster", "cost-bot"], ["karpenter"]]
    assert generate.unit_order({"a": ["b"], "b": []}) == [["b"], ["a"]]
    with pytest.raises(generate.GenerationError):
        generate.unit_order({"a": ["b"], "b": ["a"]})


def test_anomalies_come_from_cost_bot_detect(monkeypatch):
    calls = []
    real = anomaly.detect

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(generate, "detect", spy)
    results, explanations = generate.load_sample()
    out = generate.replay(results, explanations)
    assert len(calls) == len(results) - generate.LOOKBACK_DAYS  # once per checkable day

    series = anomaly.parse_cost_explorer(results)
    dates = [r["TimePeriod"]["Start"] for r in results]
    for run in out["runs"]:
        i = dates.index(run["date"])
        window = {s: c[i - generate.LOOKBACK_DAYS:i + 1] for s, c in series.items()}
        expected = real(window, min_delta_usd=generate.MIN_DELTA_USD)
        assert [(a.service, a.delta, a.z) for a in expected] == \
            [(a["service"], a["delta"], a["z"]) for a in run["anomalies"]]


def test_sample_has_planted_spikes(data):
    flagged = {(r["date"], a["service"]) for r in data["costs"]["runs"] for a in r["anomalies"]}
    assert flagged == {("2026-11-16", "Amazon Elastic Compute Cloud - Compute"),
                       ("2026-11-27", "EC2 - Other")}
    assert len(data["costs"]["dates"]) == 45


def test_explanation_goes_through_explain_and_fallback_is_real(data):
    results, explanations = generate.load_sample()
    client = generate.RecordedClient("recorded")
    from cost_bot.explain import explain

    found = anomaly.detect({"EC2": [10.0] * 7 + [11.0] * 7 + [40.0]})
    assert explain(client, found) == "recorded"
    assert client.calls[0]["model"] == MODEL
    for run in data["costs"]["runs"]:
        assert run["explanation"]["label"] == "Recorded explanation (demo)"
        assert run["explanation"]["text"] == explanations[run["date"]]
        assert run["fallback"]["text"].startswith("*AWS cost anomalies*")
    assert explain(generate.DownClient(), found) == fallback_text(found)


def test_missing_recorded_explanation_fails():
    results, _ = generate.load_sample()
    with pytest.raises(generate.GenerationError, match="no recorded explanation"):
        generate.replay(results, {})


def test_supply_chain_order_and_policy(data):
    sc = data["supply_chain"]
    stages = ["build", "scan", "sbom", "sign", "sbom-attest", "provenance"]
    assert [p["stage"] for p in sc["pipeline"]] == stages
    assert [p["runs_on"] for p in sc["pipeline"][:2]] == ["pull requests and main"] * 2
    assert all(p["runs_on"] == "main only" for p in sc["pipeline"][2:])
    k = sc["kyverno"]
    assert k["issuer"] == "https://token.actions.githubusercontent.com"
    assert k["subject"].startswith("https://github.com/prashi23/secure-landing-zone/.github/workflows/image.yaml")
    assert (k["kind"], k["action"], k["failure_policy"]) == ("ImageValidatingPolicy", "Deny", "Fail")
    assert k["images"] == "ghcr.io/prashi23/*" and k["rekor"] == "https://rekor.sigstore.dev"
    assert k["build_type"] == "https://actions.github.io/buildtypes/workflow/v1" and k["mutate_digest"]


def test_guardrail_evidence_is_in_source(data):
    assert len(data["guardrails"]) == len(generate.GUARDRAILS)
    for g in data["guardrails"]:
        path, line = g["source"].rsplit(":", 1)
        assert (REPO / path).read_text().splitlines()[int(line) - 1].strip() == g["evidence"]


def test_schema(data):
    assert data["schema_version"] == 1
    assert data["data_source"] == "sample"
    for key in ("project", "tagline", "commit", "environments", "units", "unit_waves", "costs",
                "supply_chain", "guardrails"):
        assert key in data
    c = data["costs"]
    for s in c["services"]:
        assert len(s["daily"]) == len(c["dates"]) and all(isinstance(v, float | int) for v in s["daily"])
    for run in c["runs"]:
        assert set(run) == {"date", "anomalies", "explanation", "fallback"}
        for a in run["anomalies"]:
            assert set(a) == {"service", "cost", "baseline_mean", "baseline_std", "delta", "z", "z_kind",
                              "pct_increase"}


def test_web_uses_relative_paths_and_no_innerhtml():
    html = (WEB / "index.html").read_text()
    for ref in re.findall(r'(?:src|href)="([^"]+)"', html):
        assert ref.startswith(("./", "#")), ref
    js = (WEB / "app.js").read_text()
    assert not re.search(r"\.(innerHTML|outerHTML)\b|insertAdjacentHTML|document\.write", js)
    assert re.findall(r'fetch\("([^"]+)"', js) == ["./data.json"]
    assert not re.search(r"https?://(?!www\.w3\.org/2000/svg|localhost)", js)


def test_pinned_action_refs_are_shortened():
    sha = "ed142fd0673e97e23eac54620cfb913e5ce36c25"
    pinned = generate._short_ref(f"aquasecurity/trivy-action@{sha} # v0.36.0")
    assert pinned == "aquasecurity/trivy-action@v0.36.0 · pinned"
    assert generate._short_ref("actions/attest-build-provenance@v2") == "actions/attest-build-provenance@v2"
