"""Lambda entry point: fetch costs, detect anomalies, explain, post to Slack."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from typing import Any

import httpx

from .anomaly import detect, parse_cost_explorer
from .explain import explain

log = logging.getLogger()
log.setLevel(logging.INFO)


def fetch_costs(ce: Any, today: date, lookback_days: int) -> dict[str, list[float]]:
    start = today - timedelta(days=lookback_days + 1)
    resp = ce.get_cost_and_usage(
        TimePeriod={"Start": start.isoformat(), "End": today.isoformat()},  # End is exclusive
        Granularity="DAILY",
        Metrics=["UnblendedCost"],
        GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
    )
    return parse_cost_explorer(resp["ResultsByTime"])


def run(ce: Any, secrets: dict[str, str], llm: Any, post: Any, today: date,
        lookback_days: int = 14, min_delta_usd: float = 5.0) -> dict[str, Any]:
    series = fetch_costs(ce, today, lookback_days)
    anomalies = detect(series, min_delta_usd=min_delta_usd)
    log.info("services=%d anomalies=%d", len(series), len(anomalies))
    if not anomalies:
        return {"anomalies": 0}
    message = explain(llm, anomalies)
    if url := secrets.get("slack_webhook_url"):
        post(url, message)
    return {"anomalies": len(anomalies), "message": message}


def handler(event: dict, context: Any) -> dict[str, Any]:
    import anthropic
    import boto3

    sm = boto3.client("secretsmanager")
    secrets = json.loads(sm.get_secret_value(SecretId=os.environ["SECRET_ID"])["SecretString"])
    llm = anthropic.Anthropic(api_key=secrets["anthropic_api_key"])
    ce = boto3.client("ce", region_name="us-east-1")  # Cost Explorer is a us-east-1 API

    def post(url: str, text: str) -> None:
        httpx.post(url, json={"text": text}, timeout=10).raise_for_status()

    return run(ce, secrets, llm, post, date.today(),
               lookback_days=int(os.getenv("LOOKBACK_DAYS", "14")),
               min_delta_usd=float(os.getenv("MIN_DELTA_USD", "5")))
