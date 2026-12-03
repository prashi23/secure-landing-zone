from dataclasses import dataclass, field
from datetime import date
from typing import Any

from cost_bot.anomaly import detect, parse_cost_explorer
from cost_bot.explain import SYSTEM_PROMPT, explain, fallback_text
from cost_bot.handler import run

NORMAL = [10.0, 11.0, 9.5, 10.5, 10.0, 9.0, 11.0, 10.0, 10.5, 9.5, 10.0, 11.0, 10.0, 9.5]


def test_flags_big_jump_only():
    series = {
        "Amazon Elastic Compute Cloud": NORMAL + [42.0],     # +$32, huge z: anomaly
        "Amazon S3": NORMAL + [11.5],                         # normal noise
        "AWS Lambda": [0.02] * 14 + [0.90],                   # big z, tiny dollars: ignore
        "Amazon SageMaker": [0.0] * 14 + [60.0],              # brand-new spend: anomaly
    }
    found = detect(series)
    assert [a.service for a in found] == ["Amazon SageMaker", "Amazon Elastic Compute Cloud"]
    sage, ec2 = found
    assert sage.z is None and sage.pct_increase is None
    assert ec2.z > 3 and round(ec2.pct_increase) > 200


def test_needs_enough_history():
    assert detect({"EC2": [1.0, 100.0]}) == []


def test_parse_cost_explorer_fills_missing_days():
    results = [
        {"Groups": [{"Keys": ["EC2"], "Metrics": {"UnblendedCost": {"Amount": "1.5"}}}]},
        {"Groups": []},
        {"Groups": [{"Keys": ["EC2"], "Metrics": {"UnblendedCost": {"Amount": "2"}}},
                    {"Keys": ["S3"], "Metrics": {"UnblendedCost": {"Amount": "0.1"}}}]},
    ]
    assert parse_cost_explorer(results) == {"EC2": [1.5, 0.0, 2.0], "S3": [0.0, 0.0, 0.1]}


@dataclass
class Block:
    text: str
    type: str = "text"


@dataclass
class Resp:
    content: list
    stop_reason: str = "end_turn"


class FakeLLM:
    def __init__(self, resp=None, error=None):
        self.calls: list[dict] = []
        self.resp, self.error = resp, error
        self.beta = type("B", (), {"messages": self})()

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.resp


def anomalies():
    return detect({"Amazon Elastic Compute Cloud": NORMAL + [42.0]})


def test_explain_uses_model_text():
    llm = FakeLLM(Resp([Block("*EC2 up $32/day* (~$960/month)")]))
    assert explain(llm, anomalies()).startswith("*EC2")
    call = llm.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["system"] == SYSTEM_PROMPT
    assert "Amazon Elastic Compute Cloud" in call["messages"][0]["content"]


def test_explain_falls_back_on_error_or_refusal():
    assert explain(FakeLLM(error=RuntimeError("down")), anomalies()) == fallback_text(anomalies())
    assert explain(FakeLLM(Resp([], "refusal")), anomalies()) == fallback_text(anomalies())


@dataclass
class FakeCE:
    days: list[dict]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def get_cost_and_usage(self, **kw):
        self.calls.append(kw)
        return {"ResultsByTime": self.days}


def ce_days(values):
    return [{"Groups": [{"Keys": ["EC2"], "Metrics": {"UnblendedCost": {"Amount": str(v)}}}]}
            for v in values]


def test_run_posts_to_slack_only_on_anomaly():
    posted = []
    llm = FakeLLM(Resp([Block("EC2 jumped")]))
    out = run(FakeCE(ce_days(NORMAL + [42.0])), {"slack_webhook_url": "https://hooks.example/x"},
              llm, lambda url, text: posted.append((url, text)), date(2026, 12, 3))
    assert out["anomalies"] == 1 and posted == [("https://hooks.example/x", "EC2 jumped")]

    posted.clear()
    ce = FakeCE(ce_days(NORMAL + [10.0]))
    assert run(ce, {"slack_webhook_url": "u"}, llm, lambda *a: posted.append(a),
               date(2026, 12, 3)) == {"anomalies": 0}
    assert posted == []
    assert ce.calls[0]["TimePeriod"] == {"Start": "2026-11-18", "End": "2026-12-03"}
